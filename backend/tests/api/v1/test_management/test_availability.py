"""Availability — the rule that decides whether an animal can go on a study.

Derived on every read, never stored. The addon kept `is_available` as a column
and had an `ir.cron` rewrite it on every animal every minute; each test below
names the behaviour that column got wrong.
"""

from datetime import date, timedelta

from .conftest import BASE


def _create(client, headers, species, **extra):
    payload = {"species_id": str(species.id)}
    payload.update(extra)
    response = client.post(f"{BASE}/test-systems", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _assign(client, headers, ts_id, **fields):
    payload = {"study_number": "1125-9054"}
    payload.update(fields)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/study-assignments", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _read(client, headers, ts_id):
    response = client.get(f"{BASE}/test-systems/{ts_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_an_animal_with_no_study_history_is_available(client, admin_headers, species):
    """The addon's cron searched `[('study_record','!=',False)]`, so it never
    visited an animal that had never been on a study — and `is_available`
    stayed at its `default=False`. Every newly arrived animal read as
    unavailable, forever."""
    ts = _create(client, admin_headers, species)
    assert ts["is_available"] is True
    assert ts["unavailable_reason"] is None


def test_a_dead_animal_is_never_available(client, admin_headers, species):
    ts = _create(client, admin_headers, species)
    long_ago = (date.today() - timedelta(days=3650)).isoformat()
    _assign(
        client,
        admin_headers,
        ts["id"],
        initiated_on=long_ago,
        closed_on=long_ago,
    )
    # Rested for ten years, so the study clause alone would say available.
    assert _read(client, admin_headers, ts["id"])["is_available"] is True

    response = client.patch(
        f"{BASE}/test-systems/{ts['id']}",
        headers=admin_headers,
        json={"date_of_death": date.today().isoformat()},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_available"] is False
    assert response.json()["unavailable_reason"] == "Deceased"


def test_an_archived_animal_is_not_available(client, admin_headers, species):
    ts = _create(client, admin_headers, species)
    response = client.patch(
        f"{BASE}/test-systems/{ts['id']}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_available"] is False
    assert response.json()["unavailable_reason"] == "Archived"


def test_an_animal_on_an_open_study_is_not_available(client, admin_headers, species):
    ts = _create(client, admin_headers, species)
    _assign(
        client,
        admin_headers,
        ts["id"],
        study_number="2125-9294",
        initiated_on=date.today().isoformat(),
    )
    result = _read(client, admin_headers, ts["id"])
    assert result["is_available"] is False
    assert result["unavailable_reason"] == "On study 2125-9294"


def test_an_animal_still_resting_is_not_available(
    client, admin_headers, manager_headers, species
):
    """Thirty days' rest configured, the study closed five days ago."""
    policy = client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "rest_days_after_study": 30},
    )
    assert policy.status_code == 200, policy.text

    ts = _create(client, admin_headers, species)
    closed = (date.today() - timedelta(days=5)).isoformat()
    _assign(
        client,
        admin_headers,
        ts["id"],
        initiated_on=(date.today() - timedelta(days=40)).isoformat(),
        closed_on=closed,
    )

    result = _read(client, admin_headers, ts["id"])
    assert result["is_available"] is False
    # The reason carries the figures. "Not available" on its own sends somebody
    # hunting through study records to find out for how much longer.
    assert result["unavailable_reason"] == "Resting 5 of 30 days · 25 to go"


def test_an_animal_past_its_rest_period_is_available(
    client, admin_headers, manager_headers, species
):
    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "rest_days_after_study": 30},
    )
    ts = _create(client, admin_headers, species)
    _assign(
        client,
        admin_headers,
        ts["id"],
        initiated_on=(date.today() - timedelta(days=80)).isoformat(),
        closed_on=(date.today() - timedelta(days=30)).isoformat(),
    )
    result = _read(client, admin_headers, ts["id"])
    assert result["is_available"] is True, result["unavailable_reason"]


def test_a_routine_check_rests_the_animal_for_the_shorter_period(
    client, admin_headers, manager_headers, species
):
    """The two rest periods are why `is_routine_check` exists: a health check
    is not a dosing event, and resting an animal 30 days for one wastes it."""
    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={
            "species_id": str(species.id),
            "rest_days_after_study": 30,
            "rest_days_after_routine_check": 3,
        },
    )
    closed = (date.today() - timedelta(days=5)).isoformat()

    routine = _create(client, admin_headers, species)
    _assign(
        client,
        admin_headers,
        routine["id"],
        closed_on=closed,
        is_routine_check=True,
    )

    dosed = _create(client, admin_headers, species)
    _assign(
        client, admin_headers, dosed["id"], closed_on=closed, is_routine_check=False
    )

    assert _read(client, admin_headers, routine["id"])["is_available"] is True
    assert _read(client, admin_headers, dosed["id"])["is_available"] is False


def test_the_latest_close_decides_not_the_order_rows_were_entered(
    client, admin_headers, manager_headers, species
):
    """The addon read `study_records[-1]` — the last row inserted.

    Two animals with the same two studies entered in opposite orders. Ranking
    by insertion order gets exactly one of them wrong whichever direction it
    reads, so a single animal here would pass against the bug half the time.
    Both must come out resting.
    """
    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "rest_days_after_study": 30},
    )
    recent = (date.today() - timedelta(days=2)).isoformat()
    old = (date.today() - timedelta(days=400)).isoformat()

    recent_first = _create(client, admin_headers, species)
    _assign(
        client, admin_headers, recent_first["id"], study_number="R1", closed_on=recent
    )
    _assign(client, admin_headers, recent_first["id"], study_number="O1", closed_on=old)

    old_first = _create(client, admin_headers, species)
    _assign(client, admin_headers, old_first["id"], study_number="O2", closed_on=old)
    _assign(client, admin_headers, old_first["id"], study_number="R2", closed_on=recent)

    for ts in (recent_first, old_first):
        result = _read(client, admin_headers, ts["id"])
        assert result["is_available"] is False, ts["name"]
        assert result["unavailable_reason"] == "Resting 2 of 30 days · 28 to go"


def test_available_only_filter_excludes_the_unavailable(
    client, admin_headers, manager_headers, species
):
    """ "Is in the list" is trivially true when nothing is filtered, so this
    asserts on the row that must be ABSENT as well as the one present."""
    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "rest_days_after_study": 30},
    )
    free = _create(client, admin_headers, species)
    resting = _create(client, admin_headers, species)
    _assign(
        client,
        admin_headers,
        resting["id"],
        closed_on=(date.today() - timedelta(days=1)).isoformat(),
    )

    response = client.get(
        f"{BASE}/test-systems?available_only=true", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    ids = {item["id"] for item in response.json()["items"]}
    assert free["id"] in ids
    assert resting["id"] not in ids


def test_a_species_with_no_policy_rests_for_no_days(client, admin_headers, species):
    """A missing policy means the question has never been asked. It reads as
    zero days here — the addon's Integer fields defaulted to 0 and this keeps
    that behaviour — and the dashboard is what surfaces the gap."""
    ts = _create(client, admin_headers, species)
    _assign(
        client,
        admin_headers,
        ts["id"],
        closed_on=date.today().isoformat(),
    )
    assert _read(client, admin_headers, ts["id"])["is_available"] is True
