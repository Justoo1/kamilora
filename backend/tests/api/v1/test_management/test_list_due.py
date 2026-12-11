"""What needs attention is read on the Test Systems list, beside the animal:
a Next due column and a `due_within_days` filter (Nii, 2026-10-06), fed by
the same two batched passes the Due digest uses."""

from datetime import date, timedelta

from .conftest import BASE


def _create(client, headers, species, name):
    response = client.post(
        f"{BASE}/test-systems",
        headers=headers,
        json={"species_id": str(species.id), "name": name},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _vaccinate(client, headers, ts_id, given_on, months):
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/vaccinations",
        headers=headers,
        json={
            "vaccine_type": "rabies",
            "given_on": given_on.isoformat(),
            "interval_count": months,
            "interval_unit": "months",
        },
    )
    assert response.status_code == 201, response.text


def test_the_list_says_what_is_next_due_and_filters_to_it(
    client, admin_headers, species
):
    today = date.today()
    soon = _create(client, admin_headers, species, "SOON")
    later = _create(client, admin_headers, species, "LATER")
    _create(client, admin_headers, species, "NOTHING")
    # Due in about ten days; due in about eleven months; nothing scheduled.
    _vaccinate(client, admin_headers, soon["id"], today - timedelta(days=355), 12)
    _vaccinate(client, admin_headers, later["id"], today - timedelta(days=30), 12)

    everything = client.get(f"{BASE}/test-systems", headers=admin_headers).json()
    by_name = {item["name"]: item for item in everything["items"]}
    assert by_name["SOON"]["next_due_label"] == "Vaccination"
    assert by_name["SOON"]["next_due_on"] is not None
    assert by_name["NOTHING"]["next_due_on"] is None
    assert by_name["NOTHING"]["next_due_label"] is None

    due = client.get(
        f"{BASE}/test-systems", headers=admin_headers, params={"due_within_days": 30}
    ).json()
    assert [item["name"] for item in due["items"]] == ["SOON"]

    # Overdue is included in any window: it is the thing most in need of attention.
    overdue = _create(client, admin_headers, species, "OVERDUE")
    _vaccinate(client, admin_headers, overdue["id"], today - timedelta(days=400), 12)
    due = client.get(
        f"{BASE}/test-systems", headers=admin_headers, params={"due_within_days": 0}
    ).json()
    assert [item["name"] for item in due["items"]] == ["OVERDUE"]
    assert due["items"][0]["next_due_on"] < today.isoformat()
