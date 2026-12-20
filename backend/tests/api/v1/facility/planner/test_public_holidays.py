"""Facility → Configuration → Holidays: "Add public holidays" fills in the
public holidays of the country this deployment serves (REGION)."""

from datetime import date

import pytest

# Far from the years the plan tests schedule in, so these holidays never move
# another test's necropsy.
YEAR = 2034
URL = "/facility/planner/holidays/public"


@pytest.fixture
def region(monkeypatch):
    from core.config import config

    def use(code: str) -> None:
        monkeypatch.setattr(config, "REGION", code)

    return use


@pytest.fixture
def clean_year(client, facility_manager_headers):
    def wipe():
        rows = client.get(
            "/facility/planner/holidays", headers=facility_manager_headers
        ).json()
        ids = [h["id"] for h in rows if h["day"].startswith(str(YEAR))]
        if ids:
            client.post(
                "/facility/planner/holidays/bulk-delete",
                json={"ids": ids},
                headers=facility_manager_headers,
            )

    wipe()
    yield
    wipe()


def _preview(client, headers, year=YEAR):
    resp = client.get(f"{URL}?year={year}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.usefixtures("clean_year")
def test_preview_follows_the_region(client, region, facility_manager_headers):
    region("ke")
    kenya = _preview(client, facility_manager_headers)
    assert kenya["country"] == "Kenya"
    days = {h["day"]: h["name"] for h in kenya["holidays"]}
    # Two holidays on one day share the row (Eid falls on Jamhuri Day in 2034).
    assert "Jamhuri Day" in days[f"{YEAR}-12-12"]
    assert days[f"{YEAR}-06-01"] == "Madaraka Day"

    region("us")
    us = {
        h["day"]: h["name"]
        for h in _preview(client, facility_manager_headers)["holidays"]
    }
    assert us[f"{YEAR}-07-04"] == "Independence Day"
    assert "Thanksgiving Day" in us.values()
    assert "Jamhuri Day" not in us.values()

    # The UAE calendar defaults to Arabic; the list is in English.
    region("uae")
    uae = _preview(client, facility_manager_headers)["holidays"]
    assert "National Day" in {h["name"] for h in uae}


def test_preview_defaults_to_this_year(client, region, facility_manager_headers):
    region("us")
    resp = client.get(URL, headers=facility_manager_headers)
    assert resp.status_code == 200, resp.text
    # This year in the company's time zone — at most a day from the server's.
    assert abs(resp.json()["year"] - date.today().year) <= 1


@pytest.mark.usefixtures("clean_year")
def test_add_keeps_days_already_listed(client, region, facility_manager_headers):
    region("us")
    own = client.post(
        "/facility/planner/holidays",
        json={"day": f"{YEAR}-12-25", "name": "Facility closure"},
        headers=facility_manager_headers,
    )
    assert own.status_code == 201, own.text

    preview = _preview(client, facility_manager_headers)
    christmas = next(h for h in preview["holidays"] if h["day"] == f"{YEAR}-12-25")
    assert christmas["listed_as"] == "Facility closure"

    added = client.post(URL, json={"year": YEAR}, headers=facility_manager_headers)
    assert added.status_code == 200, added.text
    body = added.json()
    assert body["country"] == "United States"
    assert body["skipped"] == 1
    assert body["added"] == len(preview["holidays"]) - 1

    rows = client.get(
        "/facility/planner/holidays", headers=facility_manager_headers
    ).json()
    listed = {h["day"]: h["name"] for h in rows if h["day"].startswith(str(YEAR))}
    assert listed[f"{YEAR}-12-25"] == "Facility closure"
    assert listed[f"{YEAR}-07-04"] == "Independence Day"

    again = client.post(URL, json={"year": YEAR}, headers=facility_manager_headers)
    assert again.json()["added"] == 0


def test_add_needs_manage_config(client, region, facility_coordinator_headers):
    region("us")
    denied = client.post(URL, json={"year": YEAR}, headers=facility_coordinator_headers)
    assert denied.status_code == 403


def test_year_and_region_refusals(client, region, facility_manager_headers):
    region("us")
    bad_year = client.get(f"{URL}?year=1990", headers=facility_manager_headers)
    assert bad_year.status_code == 422
    assert "Year must be from" in bad_year.json()["details"]["fields"]["year"]

    region("mars")
    unknown = client.get(f"{URL}?year={YEAR}", headers=facility_manager_headers)
    assert unknown.status_code == 400
    assert "no public holiday calendar" in unknown.json()["message"]


@pytest.mark.usefixtures("clean_year")
def test_the_company_country_comes_before_the_region(
    client, db, region, seeded_company, facility_manager_headers
):
    """Schools in different countries share one server (Phase 15)."""
    region("us")
    seeded_company.country = "Ghana"
    db.commit()
    try:
        ghana = _preview(client, facility_manager_headers)
        assert ghana["country"] == "Ghana"
        assert ghana["country_code"] == "GH"
        assert "Independence Day" in {h["name"] for h in ghana["holidays"]}
        assert f"{YEAR}-03-06" in {h["day"] for h in ghana["holidays"]}
    finally:
        seeded_company.country = None
        db.commit()
