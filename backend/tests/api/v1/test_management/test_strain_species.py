"""A strain's species can be corrected (Nii, 2026-10-15).

Strains are added under a species, and a slip put one under the wrong species
with no way back but delete and re-add. Edit now offers the species too, with
the rules that keep the catalogue honest:

- the species must be this company's;
- the strain keeps its name unique within the species it moves to;
- a strain an animal already carries stays where it is (the rule delete
  follows), because a test system's species and its strain's must agree.
"""

from .conftest import BASE, make_species


def _strain(client, headers, species_id, name):
    response = client.post(
        f"{BASE}/strains",
        headers=headers,
        json={"species_id": str(species_id), "name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _move(client, headers, strain_id, species_id, **body):
    return client.patch(
        f"{BASE}/strains/{strain_id}",
        headers=headers,
        json={"species_id": str(species_id) if species_id else None, **body},
    )


def test_a_strain_moves_to_the_species_it_should_have_had(
    client, db, manager_headers, species, tms_company
):
    rat = make_species(db, tms_company.id, name="Rat")
    strain = _strain(client, manager_headers, species.id, "Sprague-Dawley")

    response = _move(client, manager_headers, strain["id"], rat.id)

    assert response.status_code == 200, response.text
    assert response.json()["species_id"] == str(rat.id)
    assert response.json()["species"]["name"] == "Rat"
    under_rat = client.get(
        f"{BASE}/strains?species_id={rat.id}", headers=manager_headers
    ).json()
    assert [row["name"] for row in under_rat] == ["Sprague-Dawley"]
    under_dog = client.get(
        f"{BASE}/strains?species_id={species.id}", headers=manager_headers
    ).json()
    assert under_dog == []


def test_a_move_keeps_the_name_unique_within_the_new_species(
    client, db, manager_headers, species, tms_company
):
    rat = make_species(db, tms_company.id, name="Rat")
    _strain(client, manager_headers, rat.id, "Wistar")
    strain = _strain(client, manager_headers, species.id, "Wistar")

    response = _move(client, manager_headers, strain["id"], rat.id)
    assert response.status_code == 409, response.text
    assert (
        response.json()["message"] == "That species already has a strain named Wistar."
    )

    # Renamed on the way, it is the new name that is checked there.
    response = _move(client, manager_headers, strain["id"], rat.id, name="Wistar Han")
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Wistar Han"
    assert response.json()["species_id"] == str(rat.id)


def test_a_strain_an_animal_carries_keeps_its_species(
    client, db, manager_headers, admin_headers, species, tms_company
):
    rat = make_species(db, tms_company.id, name="Rat")
    strain = _strain(client, manager_headers, species.id, "Beagle")
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "strain_id": strain["id"],
            "name": "D-1",
            "sex": "female",
        },
    )
    assert created.status_code == 201, created.text

    response = _move(client, manager_headers, strain["id"], rat.id)
    assert response.status_code == 409, response.text
    assert response.json()["message"] == (
        "That strain is in use by one or more test systems, "
        "so its species cannot be changed."
    )

    # A rename alone still goes through, and sending the same species is not
    # a move.
    response = client.patch(
        f"{BASE}/strains/{strain['id']}",
        headers=manager_headers,
        json={"name": "Beagle (lab)", "species_id": str(species.id)},
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Beagle (lab)"
    assert response.json()["species_id"] == str(species.id)


def test_another_company_s_species_is_no_place_to_move_to(
    client, manager_headers, species, other_species
):
    strain = _strain(client, manager_headers, species.id, "Beagle")
    response = _move(client, manager_headers, strain["id"], other_species.id)
    assert response.status_code == 404, response.text


def test_a_strain_is_not_left_without_a_species(client, manager_headers, species):
    strain = _strain(client, manager_headers, species.id, "Beagle")
    response = _move(client, manager_headers, strain["id"], None)
    assert response.status_code == 422, response.text
