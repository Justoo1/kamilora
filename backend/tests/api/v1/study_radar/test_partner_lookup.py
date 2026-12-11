"""The study form's Client and Sponsor choices come from Study Radar, under
its own read right (Nii, 2026-10-17: "fix the read only access error"): the
page asked Partners for its customers, and a Study Technician, who holds no
Partners right, got 403 and blank Client and Sponsor boxes."""

from api.v1.partners.models import Partner, PartnerType


def test_a_technician_gets_the_choices_without_a_partners_right(
    client, db, seeded_company, sponsor_partner, sr_technician_headers
):
    archived = Partner(
        company_id=seeded_company.id,
        name="Zeta Archived Client",
        partner_type=PartnerType.company,
        is_customer=True,
        is_active=False,
    )
    vendor = Partner(
        company_id=seeded_company.id,
        name="Vendor Only Ltd",
        partner_type=PartnerType.company,
        is_customer=False,
        is_vendor=True,
    )
    db.add_all([archived, vendor])
    db.commit()

    # Partners itself refuses the technician...
    assert client.get("/partners/", headers=sr_technician_headers).status_code == 403

    # ...Study Radar answers: active customers, id and name only.
    response = client.get(
        "/study_radar/lookups/partners", headers=sr_technician_headers
    )
    assert response.status_code == 200, response.text
    names = [p["name"] for p in response.json()]
    assert sponsor_partner.name in names
    assert "Zeta Archived Client" not in names
    assert "Vendor Only Ltd" not in names
    assert all(set(p) == {"id", "name"} for p in response.json())

    # A study's own client is listed whatever it is.
    response = client.get(
        "/study_radar/lookups/partners",
        params=[("include", str(archived.id))],
        headers=sr_technician_headers,
    )
    assert "Zeta Archived Client" in [p["name"] for p in response.json()]


def test_someone_outside_study_radar_is_refused(client, sr_outsider_headers):
    response = client.get("/study_radar/lookups/partners", headers=sr_outsider_headers)
    assert response.status_code == 403
