"""Which vaccine an animal was given, and when the next is due.

User feedback, 2026-11-18: the Vaccinations tab said that an animal had been
vaccinated but not with what, so nobody could tell which vaccinations it had
had or what came next. The form is now Date, Next due date, Performed By and
Vaccine; the vaccines are a list a colony adds to (Configuration → Vaccines),
starting with the two Odoo knew.
"""

from .conftest import BASE
from .test_audit_trail import _thread
from .test_qa_colony import _animal


def _vaccines(client, headers, **params):
    response = client.get(f"{BASE}/vaccines", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return {row["name"]: row for row in response.json()}


def _vaccine(client, headers, name):
    response = client.post(f"{BASE}/vaccines", headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _give(client, headers, animal, expect=201, **body):
    response = client.post(
        f"{BASE}/test-systems/{animal['id']}/vaccinations",
        headers=headers,
        json={"given_on": "2026-01-10", **body},
    )
    assert response.status_code == expect, response.text
    return response.json()


def _due(client, headers, animal):
    response = client.get(f"{BASE}/test-systems/{animal['id']}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["next_vaccination_due_on"]


# ── The list of vaccines ─────────────────────────────────────────────────────


def test_a_vaccine_is_added_renamed_and_retired(client, admin_headers):
    bordetella = _vaccine(client, admin_headers, "Bordetella")
    assert "Bordetella" in _vaccines(client, admin_headers)

    renamed = client.patch(
        f"{BASE}/vaccines/{bordetella['id']}",
        headers=admin_headers,
        json={"name": "Bordetella (kennel cough)"},
    )
    assert renamed.status_code == 200, renamed.text

    retired = client.patch(
        f"{BASE}/vaccines/{bordetella['id']}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert retired.status_code == 200, retired.text
    # Off the picker, still on the configuration screen.
    assert "Bordetella (kennel cough)" not in _vaccines(client, admin_headers)
    assert "Bordetella (kennel cough)" in _vaccines(
        client, admin_headers, include_inactive=True
    )


def test_two_vaccines_cannot_share_a_name(client, admin_headers):
    _vaccine(client, admin_headers, "Bordetella")
    response = client.post(
        f"{BASE}/vaccines", headers=admin_headers, json={"name": "Bordetella"}
    )
    assert response.status_code == 409, response.text
    assert "already a vaccine named Bordetella" in response.text


def test_the_technician_recording_it_can_add_a_vaccine_but_not_change_the_list(
    client, admin_headers, user_headers, viewer_headers
):
    added = client.post(
        f"{BASE}/vaccines", headers=user_headers, json={"name": "Leptospirosis"}
    )
    assert added.status_code == 201, added.text
    vaccine_id = added.json()["id"]

    assert (
        client.patch(
            f"{BASE}/vaccines/{vaccine_id}", headers=user_headers, json={"name": "X"}
        ).status_code
        == 403
    )
    assert (
        client.delete(f"{BASE}/vaccines/{vaccine_id}", headers=user_headers).status_code
        == 403
    )
    # A viewer reads the list and adds nothing to it.
    assert "Leptospirosis" in _vaccines(client, viewer_headers)
    assert (
        client.post(
            f"{BASE}/vaccines", headers=viewer_headers, json={"name": "Y"}
        ).status_code
        == 403
    )


def test_a_vaccine_in_use_cannot_be_deleted(client, admin_headers, species):
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    unused = _vaccine(client, admin_headers, "Never given")
    animal = _animal(client, admin_headers, species)
    _give(client, admin_headers, animal, vaccine_id=vaccine["id"])

    refused = client.delete(f"{BASE}/vaccines/{vaccine['id']}", headers=admin_headers)
    assert refused.status_code == 409, refused.text
    assert "used by 1 vaccination" in refused.text

    gone = client.delete(f"{BASE}/vaccines/{unused['id']}", headers=admin_headers)
    assert gone.status_code == 204, gone.text


def test_another_tenants_vaccine_is_not_readable_or_usable(
    client, admin_headers, other_tenant_headers, species
):
    theirs = _vaccine(client, other_tenant_headers, "Elsewhere vaccine")
    assert "Elsewhere vaccine" not in _vaccines(client, admin_headers)

    animal = _animal(client, admin_headers, species)
    _give(client, admin_headers, animal, expect=404, vaccine_id=theirs["id"])
    assert (
        client.patch(
            f"{BASE}/vaccines/{theirs['id']}", headers=admin_headers, json={"name": "X"}
        ).status_code
        == 404
    )


# ── A vaccination ────────────────────────────────────────────────────────────


def test_a_vaccination_says_which_vaccine_who_gave_it_and_what_is_next(
    client, admin_headers, species
):
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    animal = _animal(client, admin_headers, species)

    row = _give(
        client,
        admin_headers,
        animal,
        vaccine_id=vaccine["id"],
        next_due_on="2027-01-10",
    )
    assert row["vaccine"] == {"id": vaccine["id"], "name": "Bordetella"}
    assert row["next_due_on"] == "2027-01-10"
    # Nobody named: it was whoever recorded it.
    assert row["administered_by"] is not None
    # The due date was entered, not worked out.
    assert row["interval_count"] is None

    listed = client.get(
        f"{BASE}/test-systems/{animal['id']}/vaccinations", headers=admin_headers
    ).json()
    assert [r["vaccine"]["name"] for r in listed] == ["Bordetella"]
    assert _due(client, admin_headers, animal) == "2027-01-10"


def test_performed_by_is_whoever_the_form_names(
    client, db, admin_headers, tms_company, species
):
    from tests.helpers.users import create_verified_user

    vet = create_verified_user(db, company_id=tms_company.id)
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    animal = _animal(client, admin_headers, species)

    row = _give(
        client,
        admin_headers,
        animal,
        vaccine_id=vaccine["id"],
        administered_by_id=str(vet.id),
    )
    assert row["administered_by"]["id"] == str(vet.id)


def test_a_one_off_vaccination_has_nothing_coming_due(client, admin_headers, species):
    vaccine = _vaccine(client, admin_headers, "One-off")
    animal = _animal(client, admin_headers, species)

    row = _give(client, admin_headers, animal, vaccine_id=vaccine["id"])
    assert row["next_due_on"] is None
    assert _due(client, admin_headers, animal) is None
    # And it is not on the due board, however far ahead it looks.
    due = client.get(
        f"{BASE}/dashboard/due", headers=admin_headers, params={"within_days": 365}
    )
    assert due.status_code == 200, due.text
    assert [i for i in due.json() if i["test_system_id"] == animal["id"]] == []


def test_the_next_due_date_cannot_be_before_the_vaccination(
    client, admin_headers, species
):
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    animal = _animal(client, admin_headers, species)

    refused = _give(
        client,
        admin_headers,
        animal,
        expect=422,
        vaccine_id=vaccine["id"],
        next_due_on="2026-01-09",
    )
    assert "Next due date must be on or after Date" in str(refused)

    row = _give(
        client,
        admin_headers,
        animal,
        vaccine_id=vaccine["id"],
        next_due_on="2026-07-10",
    )
    # Moving the date past the due date is the same mistake, made on edit.
    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}/vaccinations/{row['id']}",
        headers=admin_headers,
        json={"given_on": "2026-08-01"},
    )
    assert response.status_code == 422, response.text


def test_the_next_due_date_is_changed_and_cleared_on_edit(
    client, admin_headers, species
):
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    animal = _animal(client, admin_headers, species)
    row = _give(
        client,
        admin_headers,
        animal,
        vaccine_id=vaccine["id"],
        next_due_on="2027-01-10",
    )
    url = f"{BASE}/test-systems/{animal['id']}/vaccinations/{row['id']}"

    moved = client.patch(url, headers=admin_headers, json={"next_due_on": "2026-07-10"})
    assert moved.status_code == 200, moved.text
    assert _due(client, admin_headers, animal) == "2026-07-10"

    cleared = client.patch(url, headers=admin_headers, json={"next_due_on": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["next_due_on"] is None
    assert _due(client, admin_headers, animal) is None


def test_only_the_latest_dose_of_each_vaccine_is_still_due(
    client, admin_headers, species
):
    """Per vaccine, including ones added to the list: a Bordetella booster
    answers the earlier Bordetella date and leaves the Leptospirosis one."""
    bordetella = _vaccine(client, admin_headers, "Bordetella")
    lepto = _vaccine(client, admin_headers, "Leptospirosis")
    animal = _animal(client, admin_headers, species)

    _give(
        client,
        admin_headers,
        animal,
        vaccine_id=bordetella["id"],
        given_on="2025-01-10",
        next_due_on="2026-01-10",
    )
    _give(
        client,
        admin_headers,
        animal,
        vaccine_id=lepto["id"],
        given_on="2025-06-01",
        next_due_on="2026-06-01",
    )
    assert _due(client, admin_headers, animal) == "2026-01-10"

    # The booster: the 2026-01-10 date is answered; Leptospirosis is next.
    _give(
        client,
        admin_headers,
        animal,
        vaccine_id=bordetella["id"],
        given_on="2026-01-10",
        next_due_on="2027-01-10",
    )
    assert _due(client, admin_headers, animal) == "2026-06-01"


def test_the_due_board_names_the_vaccine(client, admin_headers, species):
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    animal = _animal(client, admin_headers, species)
    _give(
        client,
        admin_headers,
        animal,
        vaccine_id=vaccine["id"],
        given_on="2020-01-10",
        next_due_on="2021-01-10",
    )
    due = client.get(f"{BASE}/dashboard/due", headers=admin_headers).json()
    mine = [i for i in due if i["test_system_id"] == animal["id"]]
    assert [i["label"] for i in mine] == ["Bordetella"]


def test_odoos_two_vaccines_are_on_the_list_by_name(client, admin_headers, species):
    """A vaccination filed the older way, under one of Odoo's two types, is
    linked to that vaccine: the tab shows "Rabies", not a blank."""
    animal = _animal(client, admin_headers, species)
    row = _give(
        client,
        admin_headers,
        animal,
        vaccine_type="rabies",
        interval_count=1,
        interval_unit="years",
    )
    assert row["vaccine"]["name"] == "Rabies"
    assert row["vaccine"]["id"] is not None
    assert row["next_due_on"] == "2027-01-10"
    assert {"Rabies"} <= set(_vaccines(client, admin_headers))

    # Picked from the list instead, it is the same vaccine: the species
    # policy and the latest-dose rule read it as rabies either way.
    rabies = _vaccines(client, admin_headers)["Rabies"]
    again = _give(
        client,
        admin_headers,
        animal,
        vaccine_id=rabies["id"],
        given_on="2026-06-10",
        next_due_on="2027-06-10",
    )
    assert again["vaccine_type"] == "rabies"
    assert _due(client, admin_headers, animal) == "2027-06-10"


def test_a_species_policy_still_refuses_a_vaccine_picked_from_the_list(
    client, admin_headers, manager_headers, species
):
    animal = _animal(client, admin_headers, species)
    # Linking a legacy dose puts Rabies on the list.
    _give(
        client,
        admin_headers,
        animal,
        vaccine_type="rabies",
        interval_count=1,
        interval_unit="years",
    )
    rabies = _vaccines(client, admin_headers)["Rabies"]
    policy = client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={
            "species_id": str(species.id),
            "applicable_vaccines": ["distemper_parvo"],
        },
    )
    assert policy.status_code == 200, policy.text

    _give(client, admin_headers, animal, expect=422, vaccine_id=rabies["id"])
    # One added to the list since is no business of the policy's.
    other = _vaccine(client, admin_headers, "Bordetella")
    _give(client, admin_headers, animal, vaccine_id=other["id"])


def test_the_audit_trail_names_the_vaccine_and_the_dates(
    client, admin_headers, species
):
    first = _vaccine(client, admin_headers, "Bordetella")
    second = _vaccine(client, admin_headers, "Leptospirosis")
    animal = _animal(client, admin_headers, species)
    row = _give(
        client,
        admin_headers,
        animal,
        vaccine_id=first["id"],
        next_due_on="2027-01-10",
    )
    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}/vaccinations/{row['id']}",
        headers=admin_headers,
        json={"vaccine_id": second["id"], "next_due_on": "2026-07-10"},
    )
    assert response.status_code == 200, response.text

    thread = " ".join(_thread(client, admin_headers, animal["id"]))
    assert "Vaccine" in thread
    assert "Bordetella" in thread and "Leptospirosis" in thread
    assert "Next due date" in thread
    assert first["id"] not in thread and second["id"] not in thread


def test_a_vaccination_without_a_vaccine_is_refused_by_the_server(
    client, admin_headers, species
):
    """Whatever sends it: the form requires a vaccine, and so does the API."""
    animal = _animal(client, admin_headers, species)
    refused = _give(client, admin_headers, animal, expect=422)
    assert "Vaccine is required" in str(refused)

    # Nor can an edit take the vaccine off one.
    vaccine = _vaccine(client, admin_headers, "Bordetella")
    row = _give(client, admin_headers, animal, vaccine_id=vaccine["id"])
    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}/vaccinations/{row['id']}",
        headers=admin_headers,
        json={"vaccine_id": None},
    )
    assert response.status_code == 422, response.text
    # Editing something else leaves the vaccine where it is.
    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}/vaccinations/{row['id']}",
        headers=admin_headers,
        json={"comment": "left flank"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["vaccine"]["name"] == "Bordetella"
