"""The Exports page's pickers work for a plain Document Management User, who holds no
Study Radar or Deviation Tracker right."""

from .conftest import BASE, login, make_role_user


def test_a_document_user_can_find_studies_and_deviations(
    client, db, dm_company, reader, study
):
    H = reader["headers"]
    # The other apps refuse this user…
    assert client.get("/study_radar/studies", headers=H).status_code == 403
    assert client.get("/deviation_tracker/deviations", headers=H).status_code == 403

    # …and the module's own lookups serve them.
    studies = client.get(f"{BASE}/lookups/studies", headers=H, params={"q": "S000"})
    assert studies.status_code == 200, studies.text
    assert [s["study_number"] for s in studies.json()] == ["S00042"]
    by_title = client.get(
        f"{BASE}/lookups/studies", headers=H, params={"q": "toxicology"}
    ).json()
    assert [s["id"] for s in by_title] == [str(study.id)]
    assert (
        client.get(f"{BASE}/lookups/studies", headers=H, params={"q": "zzz"}).json()
        == []
    )

    creds = make_role_user(
        db=db,
        client=client,
        company=dm_company,
        groups=[("deviation_tracker", "Deviation Investigator")],
    )
    reporter = login(client, creds)
    created = client.post(
        "/deviation_tracker/deviations",
        headers=reporter,
        json={
            "record_type": "deviation",
            "description": "Balance out of calibration",
            "date_of_occurrence": "2026-02-02",
            "reported_by_id": creds["user_id"],
            "classification": "facility",
            "secondary_classification": "method",
        },
    )
    assert created.status_code == 200, created.text
    unclassified = client.post(
        "/deviation_tracker/deviations",
        headers=reporter,
        json={
            "record_type": "deviation",
            "description": "Not yet classified",
            "date_of_occurrence": "2026-02-03",
            "reported_by_id": creds["user_id"],
        },
    )
    assert unclassified.status_code == 200, unclassified.text

    deviations = client.get(f"{BASE}/lookups/deviations", headers=H)
    assert deviations.status_code == 200, deviations.text
    rows = {d["deviation_number"]: d for d in deviations.json()}
    assert (
        rows[created.json()["deviation_number"]]["discriminator"]
        == "deviation_facility_method"
    )
    assert (
        rows[created.json()["deviation_number"]]["label"]
        == "Facility – Method deviation"
    )
    assert rows[unclassified.json()["deviation_number"]]["discriminator"] is None
    searched = client.get(
        f"{BASE}/lookups/deviations", headers=H, params={"q": "calibration"}
    ).json()
    assert [d["id"] for d in searched] == [created.json()["id"]]


def test_other_tenants_rows_do_not_appear(client, other_tenant_manager, study):
    H = other_tenant_manager["headers"]
    assert client.get(f"{BASE}/lookups/studies", headers=H).json() == []
    assert client.get(f"{BASE}/lookups/deviations", headers=H).json() == []
