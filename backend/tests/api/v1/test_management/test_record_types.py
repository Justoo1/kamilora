"""Which health-record types an animal is offered (user feedback, 2026-11-19).

Two things narrow the fourteen: the deployment's switches
(`FEATURE_TB_TEST_TAB` and the rest, tested with Veterinary Care's records)
and, here, the species policy's "records that apply".
"""

from .conftest import BASE


def _offered(client, headers, animal):
    response = client.get(
        f"{BASE}/test-systems/{animal['id']}/record-types", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def _policy(client, headers, species, expect=200, **values):
    response = client.put(
        f"{BASE}/species-policies",
        headers=headers,
        json={"species_id": str(species.id), **values},
    )
    assert response.status_code == expect, response.text
    return response.json()


def test_an_animal_is_offered_every_type_until_its_species_says_otherwise(
    client, admin_headers, species, test_system
):
    assert len(_offered(client, admin_headers, test_system)) == 14

    saved = _policy(
        client,
        admin_headers,
        species,
        # Sent out of order and twice: stored once, in the tabs' order.
        not_applicable_record_types=["wormings", "vaccinations", "wormings"],
    )
    assert saved["not_applicable_record_types"] == ["wormings", "vaccinations"]

    offered = _offered(client, admin_headers, test_system)
    assert "vaccinations" not in offered and "wormings" not in offered
    assert len(offered) == 12


def test_a_type_the_animal_has_records_of_is_still_offered(
    client, admin_headers, species, test_system
):
    """Unticking a type never hides what was recorded."""
    given = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={"given_on": "2026-09-01", "vaccine_type": "rabies"},
    )
    assert given.status_code == 201, given.text
    _policy(
        client,
        admin_headers,
        species,
        not_applicable_record_types=["vaccinations", "tb-tests"],
    )
    offered = _offered(client, admin_headers, test_system)
    assert "vaccinations" in offered
    assert "tb-tests" not in offered


def test_ticking_every_type_again_offers_them_all(
    client, admin_headers, species, test_system
):
    _policy(
        client,
        admin_headers,
        species,
        rest_days_after_study=7,
        not_applicable_record_types=["dental-records"],
    )
    assert "dental-records" not in _offered(client, admin_headers, test_system)
    saved = _policy(client, admin_headers, species, not_applicable_record_types=[])
    assert saved["not_applicable_record_types"] == []
    assert saved["rest_days_after_study"] == 7
    assert len(_offered(client, admin_headers, test_system)) == 14


def test_an_unknown_record_type_is_refused(client, admin_headers, species):
    refused = _policy(
        client,
        admin_headers,
        species,
        expect=422,
        not_applicable_record_types=["x-rays"],
    )
    assert "x-rays" in str(refused)


def test_a_policy_that_only_says_every_type_applies_says_nothing(
    client, admin_headers, species
):
    _policy(client, admin_headers, species, expect=422, not_applicable_record_types=[])


def test_configuration_reads_the_types_this_deployment_keeps(
    client, admin_headers, monkeypatch
):
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_WORMING_TAB", False)
    kept = client.get(f"{BASE}/record-types", headers=admin_headers)
    assert kept.status_code == 200, kept.text
    assert "wormings" not in kept.json() and len(kept.json()) == 13
