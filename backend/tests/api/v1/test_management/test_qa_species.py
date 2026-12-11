"""QA round, species policies and strains (2026-10-12).

- A policy's weight unit is always stored, kg unless grams is picked.
- A policy that says nothing is refused, so the species stays "Set up".
- An unused species can be deleted from Species Policies, through HR's own
  delete and with HR's right; one in use is refused, naming the use.
- Strain is reported where the animal is: the census and the death records.
"""

import pytest
from fastapi import HTTPException

from api.v1.hr.models import Species
from core.config import config

from .conftest import BASE, MANAGER_GROUPS, _login, _make_role_user


@pytest.fixture
def species_admin_headers(client, db, tms_company):
    """An old Manager's groups, with HR's right to delete species."""
    return _login(
        client,
        _make_role_user(
            client,
            db,
            tms_company,
            groups=[
                *MANAGER_GROUPS,
                ("hr_training_config", "Training Config Admin"),
            ],
        ),
    )


def _policy(client, headers, species_id, **body):
    return client.put(
        f"{BASE}/species-policies",
        headers=headers,
        json={"species_id": str(species_id), **body},
    )


# ── Weights in ──────────────────────────────────────────────────────────────


def test_a_policy_saved_without_a_unit_is_kilograms(client, manager_headers, species):
    response = _policy(client, manager_headers, species.id, rest_days_after_study=30)
    assert response.status_code == 200, response.text
    assert response.json()["weight_unit"] == "kilograms"


def test_a_blank_unit_sent_on_purpose_is_kilograms_too(
    client, manager_headers, species
):
    _policy(
        client,
        manager_headers,
        species.id,
        weight_unit="grams",
        rest_days_after_study=30,
    )
    response = _policy(client, manager_headers, species.id, weight_unit=None)
    assert response.status_code == 200, response.text
    assert response.json()["weight_unit"] == "kilograms"


# ── An empty policy ─────────────────────────────────────────────────────────


def test_a_policy_that_says_nothing_is_refused(client, manager_headers, species):
    response = _policy(client, manager_headers, species.id)
    assert response.status_code == 422, response.text
    assert response.json()["message"] == (
        "Enter at least one value. A species with no rules needs no policy."
    )
    listed = client.get(f"{BASE}/species-policies", headers=manager_headers).json()
    assert all(row["species_id"] != str(species.id) for row in listed)


def test_grams_alone_is_a_policy(client, manager_headers, species):
    response = _policy(client, manager_headers, species.id, weight_unit="grams")
    assert response.status_code == 200, response.text


def test_clearing_every_value_of_a_policy_is_refused(client, manager_headers, species):
    _policy(client, manager_headers, species.id, rest_days_after_study=30)
    response = _policy(client, manager_headers, species.id, rest_days_after_study=None)
    assert response.status_code == 422, response.text


# ── Deleting a species ──────────────────────────────────────────────────────


def test_an_unused_species_is_deleted_with_its_policy(
    client, db, species_admin_headers, species
):
    species_id = species.id
    _policy(client, species_admin_headers, species_id, rest_days_after_study=30)
    response = client.delete(
        f"{BASE}/species/{species.id}", headers=species_admin_headers
    )
    assert response.status_code == 204, response.text
    db.expire_all()
    assert db.query(Species).filter(Species.id == species_id).first() is None
    listed = client.get(
        f"{BASE}/species-policies", headers=species_admin_headers
    ).json()
    assert all(row["species_id"] != str(species_id) for row in listed)


def test_a_species_in_use_is_refused_naming_the_use(
    client, species_admin_headers, admin_headers, species
):
    for name in ("A-1", "A-2"):
        client.post(
            f"{BASE}/test-systems",
            headers=admin_headers,
            json={"species_id": str(species.id), "name": name},
        )
    client.post(
        f"{BASE}/strains",
        headers=species_admin_headers,
        json={"species_id": str(species.id), "name": "Beagle"},
    )
    response = client.delete(
        f"{BASE}/species/{species.id}", headers=species_admin_headers
    )
    assert response.status_code == 409, response.text
    assert response.json()["message"] == (
        f"{species.name} is used by 2 test systems and 1 strain, so it cannot be deleted."
    )


def test_a_species_used_elsewhere_in_the_app_is_refused_in_words(
    client, db, species_admin_headers, species, monkeypatch
):
    from api.v1.hr import services as hr_services

    def refused(*args, **kwargs):
        raise HTTPException(
            status_code=409, detail="A conflicting record already exists."
        )

    monkeypatch.setattr(hr_services, "delete_species", refused)
    _policy(client, species_admin_headers, species.id, rest_days_after_study=30)
    response = client.delete(
        f"{BASE}/species/{species.id}", headers=species_admin_headers
    )
    assert response.status_code == 409, response.text
    assert response.json()["message"] == (
        f"{species.name} is used elsewhere in {config.APP_NAME} "
        "(training or facility records), "
        "so it cannot be deleted."
    )
    # The policy deleted on the way is put back with the rest of the transaction.
    listed = client.get(
        f"{BASE}/species-policies", headers=species_admin_headers
    ).json()
    assert any(row["species_id"] == str(species.id) for row in listed)


def test_deleting_a_species_needs_hr_s_right(client, manager_headers, species):
    response = client.delete(f"{BASE}/species/{species.id}", headers=manager_headers)
    assert response.status_code == 403


# ── Strain in the reports ───────────────────────────────────────────────────


def test_the_census_and_the_deaths_name_the_strain(
    client, admin_headers, manager_headers, species
):
    strain = client.post(
        f"{BASE}/strains",
        headers=manager_headers,
        json={"species_id": str(species.id), "name": "Beagle"},
    ).json()
    client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "strain_id": strain["id"],
            "name": "D-1",
            "date_of_birth": "2020-01-01",
            "date_of_death": "2026-01-10",
        },
    )
    client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "strain_id": strain["id"], "name": "L-1"},
    )
    census = client.get(f"{BASE}/reports/census", headers=manager_headers).json()
    animals = next(s for s in census["sheets"] if s["name"] == "Animals")
    assert animals["headers"][:3] == ["ID Number", "Species", "Strain"]
    living = next(row for row in animals["rows"] if row[0] == "L-1")
    assert living[2] == "Beagle"
    deaths = client.get(f"{BASE}/reports/deaths", headers=manager_headers).json()
    sheet = deaths["sheets"][0]
    assert sheet["headers"][:4] == ["Date of Death", "ID Number", "Species", "Strain"]
    assert sheet["rows"][0][3] == "Beagle"
