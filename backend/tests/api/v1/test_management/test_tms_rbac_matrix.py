"""Which role can do which job.

Every fixture here is a real user in a real security group. None of them is an
admin — `is_admin` bypasses the permission check on the server, so a suite that
tests RBAC as an admin passes whatever the matrix says.

The assertions that matter are the negative ones: "a Viewer can read" is nearly
free, "a Viewer cannot write" is the whole point.
"""

from .conftest import BASE


def test_viewer_can_read_the_colony(client, viewer_headers, test_system):
    response = client.get(f"{BASE}/test-systems", headers=viewer_headers)
    assert response.status_code == 200, response.text
    names = [item["name"] for item in response.json()["items"]]
    assert test_system["name"] in names


def test_viewer_cannot_create_a_test_system(client, viewer_headers, species):
    response = client.post(
        f"{BASE}/test-systems",
        headers=viewer_headers,
        json={"species_id": str(species.id)},
    )
    assert response.status_code == 403, response.text


def test_viewer_cannot_record_a_weight(client, viewer_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=viewer_headers,
        json={"value": "12.5", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    assert response.status_code == 403, response.text


def test_user_can_record_a_weight(client, user_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/weights",
        headers=user_headers,
        json={"value": "12.5", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )
    assert response.status_code == 201, response.text


def test_user_cannot_configure_strains(client, user_headers, species):
    """`configure` is the line between doing the work and reshaping the rules.
    A technician records weights all day and never invents a strain."""
    response = client.post(
        f"{BASE}/strains",
        headers=user_headers,
        json={"species_id": str(species.id), "name": "Sprague-Dawley"},
    )
    assert response.status_code == 403, response.text


def test_user_cannot_set_a_species_policy(client, user_headers, species):
    response = client.put(
        f"{BASE}/species-policies",
        headers=user_headers,
        json={"species_id": str(species.id), "rest_days_after_study": 10},
    )
    assert response.status_code == 403, response.text


def test_manager_can_configure_strains(client, manager_headers, species):
    response = client.post(
        f"{BASE}/strains",
        headers=manager_headers,
        json={"species_id": str(species.id), "name": "Sprague-Dawley"},
    )
    assert response.status_code == 201, response.text


def test_user_cannot_delete_a_test_system(client, user_headers, test_system):
    """Delete is the Super User's, as Odoo's unlink was. Everyone else
    archives — the weights and exam history of an animal that lived here are
    the colony's record."""
    response = client.delete(
        f"{BASE}/test-systems/{test_system['id']}", headers=user_headers
    )
    assert response.status_code == 403, response.text


def test_manager_can_archive_a_test_system(client, manager_headers, test_system):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=manager_headers,
        json={"is_active": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False


def test_admin_can_delete_a_test_system(client, admin_headers, test_system):
    response = client.delete(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.status_code == 204, response.text
    gone = client.get(f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers)
    assert gone.status_code == 404


def test_a_user_with_no_test_management_group_is_refused(client, db, tms_company):
    """Holding an account is not holding a role. Somebody with a login and no
    group of this module's must not read the colony at all."""
    from .conftest import _login, _make_role_user

    creds = _make_role_user(client, db, tms_company, groups=[])
    headers = _login(client, creds)
    response = client.get(f"{BASE}/test-systems", headers=headers)
    assert response.status_code == 403, response.text


# ── The identity lock ────────────────────────────────────────────────────────
# Odoo's `change_id`: a Boolean the form forced False on every write and showed
# only to super users, so the identity fields were locked for everyone and a
# super user unlocked them for one edit. Here it is a verb, the Test System
# Super User's.


def test_a_user_can_edit_the_running_record(client, user_headers, test_system):
    """Everything that is not identity. A vet records a death, corrects a chip
    ID and adds a note without needing anything special."""
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=user_headers,
        json={
            "date_of_death": "2026-09-01",
            "chip_id": "985141000099999",
            "additional_notes": "Found unresponsive at morning checks.",
            "temperament": "Calm",
            "is_surgery_attempted": "no",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["date_of_death"] == "2026-09-01"


def test_a_user_cannot_change_which_animal_it_is(client, user_headers, test_system):
    """A study report citing TS00042 has to keep meaning the same beagle."""
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=user_headers,
        json={"name": "TS99999"},
    )
    assert response.status_code == 403, response.text
    message = response.json()["message"]
    # Names the field and says what the rest of the record can still do, so the
    # reader knows whether to go and find an admin or just edit something else.
    assert "ID number" in message
    assert "amend identity" in message


def test_the_refusal_names_every_locked_field_that_was_changed(
    client, db, user_headers, admin_headers, species, tms_company, test_system
):
    """All three already have values, so all three are amendments and all three
    are named. A refusal that mentions one of the three sends the reader back
    to try again with the other two."""
    from .conftest import make_species

    seeded = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"date_of_birth": "2024-01-01"},
    )
    assert seeded.status_code == 200, seeded.text

    other = make_species(db, tms_company.id, name="Sprague Rat")
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=user_headers,
        json={
            "species_id": str(other.id),
            "sex": "male",
            "date_of_birth": "2023-06-15",
        },
    )
    assert response.status_code == 403, response.text
    message = response.json()["message"]
    for label in ("species", "sex", "date of birth"):
        assert label in message, message


def test_an_admin_can_change_the_identity(client, admin_headers, test_system):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=admin_headers,
        json={"name": "TS99999"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "TS99999"


def test_re_sending_an_unchanged_identity_field_is_not_a_refusal(
    client, user_headers, test_system
):
    """The check is on what would CHANGE, not on what was sent. A form that
    PATCHes the whole record every time must not be refused for re-sending the
    species the animal already has."""
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=user_headers,
        json={
            "species_id": test_system["species"]["id"],
            "sex": test_system["sex"],
            "name": test_system["name"],
            "additional_notes": "Edited through a form that sends everything.",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["additional_notes"].startswith("Edited through")


def test_a_viewer_cannot_edit_identity_either(client, viewer_headers, test_system):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=viewer_headers,
        json={"name": "TS88888"},
    )
    assert response.status_code == 403, response.text


def test_a_user_can_fill_in_a_blank_identity_field(
    client, admin_headers, user_headers, species
):
    """Identity must not DRIFT. Setting something nobody had set is not drift,
    it is the arrival paperwork — animals created from a purchase order line
    have no date of birth and no strain until somebody types them."""
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id)},
    )
    assert created.status_code == 201, created.text
    animal = created.json()
    assert animal["date_of_birth"] is None
    assert animal["sex"] is None

    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}",
        headers=user_headers,
        json={"date_of_birth": "2024-01-01", "sex": "female"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["date_of_birth"] == "2024-01-01"


def test_but_cannot_change_one_that_was_already_set(
    client, admin_headers, user_headers, species
):
    """The row that must be refused. Filling a blank is allowed; moving a value
    that exists is the thing the lock is for."""
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "date_of_birth": "2024-01-01"},
    )
    assert created.status_code == 201, created.text

    response = client.patch(
        f"{BASE}/test-systems/{created.json()['id']}",
        headers=user_headers,
        json={"date_of_birth": "2023-06-15"},
    )
    assert response.status_code == 403, response.text
    assert "date of birth" in response.json()["message"]


def test_clearing_a_set_identity_field_is_still_an_amendment(
    client, admin_headers, user_headers, species
):
    """Blanking a species is not "filling a blank" — it is erasing one."""
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "date_of_birth": "2024-01-01"},
    )
    response = client.patch(
        f"{BASE}/test-systems/{created.json()['id']}",
        headers=user_headers,
        json={"date_of_birth": None},
    )
    assert response.status_code == 403, response.text


# ── Archiving ────────────────────────────────────────────────────────────────
# Test System Archivist, as in Odoo. Archiving takes the animal off every list
# and board, and the users asked that only the people running the colony do
# that.


def test_a_user_cannot_archive_a_test_system(client, user_headers, test_system):
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=user_headers,
        json={"is_active": False},
    )
    assert response.status_code == 403, response.text
    assert "archive" in response.json()["message"]


def test_a_user_re_sending_is_active_unchanged_is_not_refused(
    client, user_headers, test_system
):
    # A form that PATCHes the whole record sends is_active as it already is.
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=user_headers,
        json={"is_active": True, "chip_id": "985141000000002"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["chip_id"] == "985141000000002"


def test_a_manager_can_restore_an_archived_test_system(
    client, manager_headers, test_system
):
    client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=manager_headers,
        json={"is_active": False},
    )
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}",
        headers=manager_headers,
        json={"is_active": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is True
