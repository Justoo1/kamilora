"""Vaccinations, physical exams and the countersignature rule."""

import pytest

from .conftest import BASE


def _vaccinate(client, headers, ts_id, **fields):
    payload = {
        "vaccine_type": "rabies",
        "given_on": "2026-01-31",
        "interval_count": 12,
        "interval_unit": "months",
    }
    payload.update(fields)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/vaccinations", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _parts(client, headers):
    response = client.get(f"{BASE}/exam-parts", headers=headers)
    assert response.status_code == 200, response.text
    parts = response.json()
    assert parts, "the seeded exam parts are what these tests build findings from"
    return parts


def _exam(client, headers, ts_id, findings=None, **fields):
    payload = {"examined_on": "2026-09-01", "findings": findings or []}
    payload.update(fields)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/physical-exams", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


# ── Vaccination due dates ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("given_on", "count", "unit", "expected"),
    [
        # The addon converted months to weeks (`duration * 4.34524`) and added a
        # timedelta, so a year from the 31st landed a day or two early and drifted
        # further on every renewal.
        ("2026-01-31", 12, "months", "2027-01-31"),
        ("2026-01-31", 1, "months", "2026-02-28"),
        # 2028 is a leap year; 2029 is not.
        ("2028-02-29", 1, "years", "2029-02-28"),
        ("2026-09-01", 14, "days", "2026-09-15"),
        ("2026-09-01", 3, "weeks", "2026-09-22"),
    ],
)
def test_next_due_is_calendar_arithmetic(
    client, admin_headers, test_system, given_on, count, unit, expected
):
    row = _vaccinate(
        client,
        admin_headers,
        test_system["id"],
        given_on=given_on,
        interval_count=count,
        interval_unit=unit,
    )
    assert row["next_due_on"] == expected


def test_changing_only_the_interval_moves_the_due_date(
    client, admin_headers, test_system
):
    """Recomputed from what the row ends up holding, not from what arrived —
    a payload carrying only the interval still has to move the date."""
    row = _vaccinate(client, admin_headers, test_system["id"])
    assert row["next_due_on"] == "2027-01-31"

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations/{row['id']}",
        headers=admin_headers,
        json={"interval_count": 6},
    )
    assert response.status_code == 200, response.text
    assert response.json()["next_due_on"] == "2026-07-31"


def test_changing_only_the_given_date_moves_the_due_date(
    client, admin_headers, test_system
):
    row = _vaccinate(client, admin_headers, test_system["id"])
    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations/{row['id']}",
        headers=admin_headers,
        json={"given_on": "2026-03-15"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["next_due_on"] == "2027-03-15"


def test_the_animals_next_due_date_is_the_soonest_live_one(
    client, admin_headers, test_system
):
    """Across vaccine types, and only the latest dose of each type counts.

    The rabies booster below supersedes the first one, so the 2026 due date it
    replaced must not be what the animal reports — and the distemper shot, due
    sooner than the live rabies one, is what should surface.
    """
    _vaccinate(
        client,
        admin_headers,
        test_system["id"],
        vaccine_type="rabies",
        given_on="2025-01-01",
        interval_count=12,
        interval_unit="months",
    )
    _vaccinate(
        client,
        admin_headers,
        test_system["id"],
        vaccine_type="rabies",
        given_on="2026-01-01",
        interval_count=12,
        interval_unit="months",
    )
    _vaccinate(
        client,
        admin_headers,
        test_system["id"],
        vaccine_type="distemper_parvo",
        given_on="2026-01-01",
        interval_count=6,
        interval_unit="months",
    )

    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    # 2026-07-01 (distemper), not 2026-01-01 (the superseded rabies row).
    assert response.json()["next_vaccination_due_on"] == "2026-07-01"


# ── Physical exams ───────────────────────────────────────────────────────────


def test_an_exam_records_a_finding_per_body_part(client, admin_headers, test_system):
    parts = _parts(client, admin_headers)
    exam = _exam(
        client,
        admin_headers,
        test_system["id"],
        findings=[
            {"part_id": parts[0]["id"], "appearance": "normal"},
            {
                "part_id": parts[1]["id"],
                "appearance": "abnormal",
                "description": "Slight discharge, left eye",
            },
        ],
    )
    assert len(exam["findings"]) == 2
    abnormal = [f for f in exam["findings"] if f["appearance"] == "abnormal"]
    assert len(abnormal) == 1
    assert abnormal[0]["description"] == "Slight discharge, left eye"


def test_the_same_body_part_twice_is_refused(client, admin_headers, test_system):
    parts = _parts(client, admin_headers)
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams",
        headers=admin_headers,
        json={
            "examined_on": "2026-09-01",
            "findings": [
                {"part_id": parts[0]["id"], "appearance": "normal"},
                {"part_id": parts[0]["id"], "appearance": "abnormal"},
            ],
        },
    )
    assert response.status_code == 422, response.text


def test_an_examiner_cannot_review_their_own_exam(client, admin_headers, test_system):
    """Odoo's `mark_reveiwed` wrote the current uid unconditionally. This admin
    holds `review_exam` and every other verb, and still cannot sign their own
    work — the rule is the service's, not the permission's."""
    exam = _exam(client, admin_headers, test_system["id"])
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}/review",
        headers=admin_headers,
    )
    assert response.status_code == 409, response.text
    assert "other than its examiner" in response.json()["message"]


def test_a_second_person_can_review_it(
    client, admin_headers, manager_headers, test_system
):
    exam = _exam(client, admin_headers, test_system["id"])
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}/review",
        headers=manager_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_reviewed"] is True
    assert body["reviewed_on"] is not None
    assert body["reviewed_by"]["id"] != body["examiner"]["id"]


def test_a_user_without_the_review_verb_cannot_countersign(
    client, admin_headers, user_headers, test_system
):
    """A technician records exams all day. Attesting to somebody else's is a
    separate duty, and `review_exam` is deliberately not implied by `update`."""
    exam = _exam(client, admin_headers, test_system["id"])
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}/review",
        headers=user_headers,
    )
    assert response.status_code == 403, response.text


def test_a_reviewed_exam_can_no_longer_be_edited(
    client, admin_headers, manager_headers, test_system
):
    """A countersignature attests to what the exam said when it was signed.
    Editing afterwards leaves the reviewer's name against findings they never
    saw."""
    parts = _parts(client, admin_headers)
    exam = _exam(
        client,
        admin_headers,
        test_system["id"],
        findings=[{"part_id": parts[0]["id"], "appearance": "normal"}],
    )
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}/review",
        headers=manager_headers,
    )

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}",
        headers=admin_headers,
        json={"comment": "second thoughts"},
    )
    assert response.status_code == 409, response.text

    findings_edit = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}",
        headers=admin_headers,
        json={"findings": [{"part_id": parts[0]["id"], "appearance": "abnormal"}]},
    )
    assert findings_edit.status_code == 409, findings_edit.text


def test_an_exam_cannot_be_reviewed_twice(
    client, admin_headers, manager_headers, viewer_headers, test_system
):
    exam = _exam(client, admin_headers, test_system["id"])
    first = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}/review",
        headers=manager_headers,
    )
    assert first.status_code == 200, first.text
    second = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}/review",
        headers=manager_headers,
    )
    assert second.status_code == 409, second.text


def test_physical_due_date_follows_the_species_policy(
    client, admin_headers, manager_headers, species, test_system
):
    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "physical_interval_months": 6},
    )
    _exam(client, admin_headers, test_system["id"], examined_on="2026-03-15")

    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["last_physical_on"] == "2026-03-15"
    assert response.json()["physical_due_on"] == "2026-09-15"


def test_an_animal_never_examined_has_no_due_date(client, admin_headers, test_system):
    """Never examined is not the same as overdue, and the due-date report reads
    the two differently."""
    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.json()["last_physical_on"] is None
    assert response.json()["physical_due_on"] is None


def test_physical_due_defaults_to_twelve_months_without_a_policy(
    client, admin_headers, test_system
):
    """What the colony is used to — the addon hardcoded twelve months."""
    _exam(client, admin_headers, test_system["id"], examined_on="2026-03-15")
    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.json()["physical_due_on"] == "2027-03-15"


# ── Pain category and dosing counts ──────────────────────────────────────────


def test_highest_pain_category_is_the_maximum_not_the_most_frequent(
    client, admin_headers, test_system
):
    """The addon's stored `highest_pain` was a Counter's mode under the label
    "Highest Pain Category", while its own report used the maximum. USDA
    reporting wants the most severe category the animal experienced."""
    for category in ("b", "b", "b", "e"):
        response = client.post(
            f"{BASE}/test-systems/{test_system['id']}/study-assignments",
            headers=admin_headers,
            json={
                "study_number": f"S-{category}",
                "pain_category": category,
                "closed_on": "2020-01-01",
            },
        )
        assert response.status_code == 201, response.text

    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.json()["highest_pain_category"] == "e"


def test_routine_checks_do_not_count_as_dosing(client, admin_headers, test_system):
    for is_routine in (False, False, True):
        client.post(
            f"{BASE}/test-systems/{test_system['id']}/study-assignments",
            headers=admin_headers,
            json={
                "study_number": "S-1",
                "is_routine_check": is_routine,
                "closed_on": "2020-01-01",
            },
        )
    response = client.get(
        f"{BASE}/test-systems/{test_system['id']}", headers=admin_headers
    )
    assert response.json()["times_dosed"] == 2


def test_a_study_cannot_close_before_it_starts(client, admin_headers, test_system):
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=admin_headers,
        json={
            "study_number": "S-1",
            "initiated_on": "2026-06-01",
            "closed_on": "2026-05-01",
        },
    )
    assert response.status_code == 422, response.text


def test_closing_a_study_is_checked_against_the_date_already_on_the_row(
    client, admin_headers, test_system
):
    """Closing sends only `closed_on`. Validating that alone against nothing
    would let it land before an initiation date the row already carries."""
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=admin_headers,
        json={"study_number": "S-1", "initiated_on": "2026-06-01"},
    )
    assert created.status_code == 201, created.text

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments/{created.json()['id']}",
        headers=admin_headers,
        json={"closed_on": "2026-05-01"},
    )
    assert response.status_code == 422, response.text


# ── The small records ────────────────────────────────────────────────────────


def test_blood_work_and_dental_round_trip(client, admin_headers, test_system):
    ts_id = test_system["id"]

    blood = client.post(
        f"{BASE}/test-systems/{ts_id}/blood-work",
        headers=admin_headers,
        json={"drawn_on": "2026-09-01", "comment": "CBC + chem panel"},
    )
    assert blood.status_code == 201, blood.text
    assert blood.json()["drawn_by"] is not None

    dental = client.post(
        f"{BASE}/test-systems/{ts_id}/dental-records",
        headers=admin_headers,
        json={"recorded_on": "2026-09-01", "reason": "Routine check"},
    )
    assert dental.status_code == 201, dental.text
    assert dental.json()["reason"] == "Routine check"

    for path in ("blood-work", "dental-records"):
        listing = client.get(
            f"{BASE}/test-systems/{ts_id}/{path}", headers=admin_headers
        )
        assert listing.status_code == 200, listing.text
        assert len(listing.json()) == 1


def test_implant_is_gone_from_the_api(client):
    """The users removed the Implant tab (the users' UPDATES list, 2026-09-14) and Nii had
    the table and routes go with it (2026-11-08). Nothing here should answer
    for implants, so a route creeping back is a failure."""
    from tests.helpers.routes import route_paths

    assert not [p for p in route_paths(client.app) if "implant" in p]


def test_a_child_row_cannot_be_reached_through_another_animals_url(
    client, admin_headers, species, test_system
):
    """The row id is real and the caller owns both animals — only the parent is
    wrong. Without the parent filter this files an edit against animal B's
    history using animal A's record."""
    other = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id)},
    )
    assert other.status_code == 201, other.text

    vaccination = _vaccinate(client, admin_headers, test_system["id"])
    response = client.patch(
        f"{BASE}/test-systems/{other.json()['id']}/vaccinations/{vaccination['id']}",
        headers=admin_headers,
        json={"comment": "filed against the wrong animal"},
    )
    assert response.status_code == 404, response.text


# ── Which vaccines a species is given ────────────────────────────────────────
# The addon's `is_primate`: it hid the Rabies tab when the species name was not
# one of dog, cat or ferret, and left the model wide open. Stored per species
# here, and enforced.


def test_every_vaccine_applies_until_somebody_narrows_it(
    client, admin_headers, test_system
):
    """NULL means the question has not been asked, and a tenant that never
    opens the species policy screen behaves exactly as before."""
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": "2026-01-01",
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert response.status_code == 201, response.text


def test_a_vaccine_the_species_is_not_given_is_refused(
    client, admin_headers, manager_headers, species, test_system
):
    """A rabies dose on a species that does not get rabies is a typo, and the
    cost of the typo is a due date that nags forever on an animal nobody will
    ever vaccinate."""
    policy = client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={
            "species_id": str(species.id),
            "applicable_vaccines": ["distemper_parvo"],
        },
    )
    assert policy.status_code == 200, policy.text
    assert policy.json()["applicable_vaccines"] == ["distemper_parvo"]

    refused = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": "2026-01-01",
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert refused.status_code == 422, refused.text
    message = refused.json()["message"]
    # Names the species and where to change the rule — the reader may well be
    # right and the policy wrong.
    assert "Beagle Dog" in message
    assert "Species Policies" in message

    # And the one that DOES apply still goes in. The row that must be allowed,
    # beside the one that must not.
    allowed = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "distemper_parvo",
            "given_on": "2026-01-01",
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert allowed.status_code == 201, allowed.text


def test_an_empty_list_means_none_of_them(
    client, admin_headers, manager_headers, species, test_system
):
    """Distinct from NULL. "Asked and answered: this species is vaccinated for
    nothing" is a real configuration, and it has to survive a round trip."""
    policy = client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={"species_id": str(species.id), "applicable_vaccines": []},
    )
    assert policy.status_code == 200, policy.text
    assert policy.json()["applicable_vaccines"] == []

    refused = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": "2026-01-01",
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert refused.status_code == 422, refused.text


def test_editing_a_vaccination_onto_an_inapplicable_type_is_refused(
    client, admin_headers, manager_headers, species, test_system
):
    """The back door. Recording an allowed type and then editing it to a
    disallowed one would land exactly the row the create path refuses."""
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": "2026-01-01",
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert created.status_code == 201, created.text

    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={
            "species_id": str(species.id),
            "applicable_vaccines": ["distemper_parvo"],
        },
    )

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations/{created.json()['id']}",
        headers=admin_headers,
        json={"vaccine_type": "rabies"},
    )
    assert response.status_code == 422, response.text


def test_narrowing_the_policy_leaves_history_alone(
    client, admin_headers, manager_headers, species, test_system
):
    """Flag, do not rewrite. A dose that was given was given, whatever the
    policy says afterwards — deleting or hiding it would lose a clinical record
    because somebody edited a setting."""
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": "2026-01-01",
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert created.status_code == 201, created.text

    client.put(
        f"{BASE}/species-policies",
        headers=manager_headers,
        json={
            "species_id": str(species.id),
            "applicable_vaccines": ["distemper_parvo"],
        },
    )

    listing = client.get(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations", headers=admin_headers
    )
    assert listing.status_code == 200, listing.text
    assert len(listing.json()) == 1
    assert listing.json()[0]["vaccine_type"] == "rabies"


# ── Who examined ─────────────────────────────────────────────────────────────


def test_the_examiner_defaults_to_whoever_records_the_exam(
    client, admin_headers, test_system
):
    exam = _exam(client, admin_headers, test_system["id"])
    assert exam["examiner"] is not None


def test_the_examiner_can_be_picked(client, admin_headers, user_headers, test_system):
    """Odoo's "Examined and Recorded By" defaulted to you and could be changed:
    a technician entering the vet's sheet names the vet."""
    me = _exam(client, admin_headers, test_system["id"])["examiner"]["id"]
    directory = client.get("/users/directory", headers=admin_headers).json()
    somebody_else = next(u["id"] for u in directory if u["id"] != me)

    exam = _exam(client, admin_headers, test_system["id"], examiner_id=somebody_else)
    assert exam["examiner"]["id"] == somebody_else

    changed = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}",
        headers=admin_headers,
        json={"examiner_id": me},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["examiner"]["id"] == me


def test_an_examiner_from_another_tenant_is_refused(
    client, admin_headers, other_tenant_headers, test_system
):
    stranger = client.get("/users/directory", headers=other_tenant_headers).json()[0][
        "id"
    ]
    response = client.post(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams",
        headers=admin_headers,
        json={"examined_on": "2026-09-01", "examiner_id": stranger, "findings": []},
    )
    assert response.status_code in (403, 404), response.text
