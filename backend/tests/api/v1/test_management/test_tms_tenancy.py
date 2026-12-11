"""Nothing crosses a tenant boundary.

Every assertion here uses a foreign user who holds every test management group in
their own company. That is what makes a 404 mean "not yours" rather than "you
lack the permission" — with a weaker foreign role, a 403 would pass these tests
while the leak stayed open.

404 and not 403 throughout: a 403 confirms the row exists, which is enough to
enumerate another tenant's colony by id.
"""

from .conftest import BASE, make_species


def test_a_foreign_admin_cannot_read_the_colony_list(
    client, admin_headers, other_tenant_headers, test_system
):
    response = client.get(f"{BASE}/test-systems", headers=other_tenant_headers)
    assert response.status_code == 200, response.text
    ids = {item["id"] for item in response.json()["items"]}
    assert test_system["id"] not in ids


def test_a_foreign_admin_cannot_read_one_test_system(
    client, other_tenant_headers, test_system
):
    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=other_tenant_headers
    )
    assert response.status_code == 404, response.text


def test_a_foreign_admin_cannot_edit_one_test_system(
    client, other_tenant_headers, test_system
):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=other_tenant_headers,
        json={"temperament": "edited from another tenant"},
    )
    assert response.status_code == 404, response.text


def test_a_foreign_admin_cannot_delete_one_test_system(
    client, admin_headers, other_tenant_headers, test_system
):
    response = client.delete(
        f"{BASE}/test-systems/{test_system['id']}", headers=other_tenant_headers
    )
    assert response.status_code == 404, response.text
    # And it is still there afterwards.
    assert (
        client.get(
            f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
        ).status_code
        == 200
    )


def test_a_foreign_admin_cannot_attach_a_weight(
    client, other_tenant_headers, test_system
):
    """The child route carries the parent id in the path, so this is the shape
    that leaks if the service trusts the path instead of re-checking ownership."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=other_tenant_headers,
        json={"value": "12", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    assert response.status_code == 404, response.text


def test_a_foreign_admin_cannot_read_weights(
    client, admin_headers, other_tenant_headers, test_system
):
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=admin_headers,
        json={"value": "12", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}/weights", headers=other_tenant_headers
    )
    assert response.status_code == 404, response.text


def test_a_foreign_admin_cannot_attach_a_study_assignment(
    client, other_tenant_headers, test_system
):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=other_tenant_headers,
        json={"study_number": "1125-9054"},
    )
    assert response.status_code == 404, response.text


def test_a_test_system_cannot_be_created_against_another_tenants_species(
    client, admin_headers, other_species
):
    """The FK alone would accept this — Postgres has no opinion about which
    company a species row belongs to. The animal would then read back with
    another tenant's species name on it."""
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(other_species.id)},
    )
    assert response.status_code == 404, response.text


def test_a_test_system_cannot_be_moved_to_another_tenants_species(
    client, admin_headers, test_system, other_species
):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"species_id": str(other_species.id)},
    )
    assert response.status_code == 404, response.text


def test_a_strain_cannot_be_created_against_another_tenants_species(
    client, manager_headers, other_species
):
    response = client.post(
        f"{BASE}/strains",
        headers=manager_headers,
        json={"species_id": str(other_species.id), "name": "Beagle"},
    )
    assert response.status_code == 404, response.text


def test_a_species_policy_cannot_be_set_for_another_tenants_species(
    client, manager_headers, other_species
):
    response = client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(other_species.id), "rest_days_after_study": 30},
    )
    assert response.status_code == 404, response.text


def test_a_strain_of_a_different_species_is_refused(
    client, db, admin_headers, manager_headers, species, tms_company
):
    """A Beagle is not a strain of rat. Both rows belong to the caller, so this
    is a domain rule rather than a tenancy one — and 422 rather than 404,
    because the strain does exist and the caller may see it."""
    other_local_species = make_species(db, tms_company.id, name="Sprague Rat")
    strain = client.post(
        f"{BASE}/strains",
        headers=manager_headers,
        json={"species_id": str(other_local_species.id), "name": "Sprague-Dawley"},
    )
    assert strain.status_code == 201, strain.text

    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "strain_id": strain.json()["id"]},
    )
    assert response.status_code == 422, response.text


def test_exam_parts_are_not_shared_between_tenants(
    client, admin_headers, other_tenant_headers
):
    """Both tenants get the same eight seeded names. They must still be
    different rows — this asserts the ids are disjoint, not the labels."""
    mine = client.get(f"{BASE}/exam-parts", headers=admin_headers)
    theirs = client.get(f"{BASE}/exam-parts", headers=other_tenant_headers)
    assert mine.status_code == 200 and theirs.status_code == 200

    my_ids = {p["id"] for p in mine.json()}
    their_ids = {p["id"] for p in theirs.json()}
    assert my_ids and their_ids, "both tenants should have seeded parts"
    assert my_ids.isdisjoint(their_ids)
