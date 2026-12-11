"""The status ladder, the activity catalogue, and the milestone templates.

The ladder is the part of the configuration that revenue recognition reads
directly, so the tests here are mostly about the properties the revenue engine
depends on: a unique sequence, percentages that sum to 100, and stable codes.
"""

import itertools
import uuid

import pytest


def _new_code(prefix: str = "probe") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _statuses(client, headers):
    return client.get("/study_radar/statuses", headers=headers).json()


def _by_code(rows):
    return {r["code"]: r for r in rows}


# ── The seeded ladder ─────────────────────────────────────────────────────────


def test_the_ladder_is_seeded_in_sequence_order(
    client, seeded_config, sr_admin_headers
):
    rows = _statuses(client, sr_admin_headers)
    sequences = [r["sequence"] for r in rows]
    assert sequences == sorted(sequences)


def test_the_seeded_percentages_sum_to_100(client, seeded_config, sr_admin_headers):
    """Spec 9.10 lists "statuses whose percentages don't sum to 100" as a data
    quality check; the shipped defaults must not already trip it."""
    check = client.get(
        "/study_radar/statuses/ladder-check", headers=sr_admin_headers
    ).json()
    assert check["is_balanced"], check["message"]
    assert check["total_percentage"] == pytest.approx(100.0)


def test_every_lifecycle_state_has_a_status(client, seeded_config, sr_admin_headers):
    """Status is derived from milestones and drives the percentage; a state with
    no status would earn nothing. The legacy data had no row for blue_sky or
    won, so a study in either derived no status at all."""
    from api.v1.study_radar.domain.state_machine import StudyState

    associations = {r["state_association"] for r in _statuses(client, sr_admin_headers)}
    missing = {s.value for s in StudyState} - associations
    assert not missing, f"states with no status: {sorted(missing)}"


def test_experimental_is_the_status_the_revenue_engine_prorates(
    client, seeded_config, sr_admin_headers
):
    """domain/revenue.py keys the pro-rata slice on the code `experimental`, not
    on a display name — this is the seed side of that contract (spec 9.5)."""
    from api.v1.study_radar.domain.revenue import EXPERIMENTAL_CODE

    rows = _by_code(_statuses(client, sr_admin_headers))
    assert EXPERIMENTAL_CODE in rows
    assert float(rows[EXPERIMENTAL_CODE]["percentage"]) > 0


def test_terminated_is_seeded_but_inactive(client, seeded_config, sr_admin_headers):
    """It carries 100%, so leaving it active would break the ladder total for
    every tenant that never uses it."""
    active = _by_code(_statuses(client, sr_admin_headers))
    assert "terminated" not in active

    all_rows = _by_code(
        client.get(
            "/study_radar/statuses?include_inactive=true", headers=sr_admin_headers
        ).json()
    )
    assert all_rows["terminated"]["is_active"] is False


# ── Ladder invariants ─────────────────────────────────────────────────────────


def test_two_statuses_cannot_share_a_sequence(client, seeded_config, sr_admin_headers):
    """Status derivation picks "the earliest-sequenced incomplete milestone", so
    a shared sequence makes the derived status ambiguous."""
    taken = _statuses(client, sr_admin_headers)[0]["sequence"]
    response = client.post(
        "/study_radar/statuses",
        headers=sr_admin_headers,
        json={"code": _new_code("dup_seq"), "name": "Clash", "sequence": taken},
    )
    assert response.status_code == 409, response.text


@pytest.mark.parametrize("bad_percentage", [-1, 101])
def test_a_percentage_outside_0_to_100_is_rejected(
    client, seeded_config, sr_admin_headers, bad_percentage
):
    response = client.post(
        "/study_radar/statuses",
        headers=sr_admin_headers,
        json={
            "code": _new_code("bad_pct"),
            "name": "Out of range",
            "sequence": 9000,
            "percentage": bad_percentage,
        },
    )
    assert response.status_code == 422, response.text


def test_the_ladder_check_reports_an_unbalanced_ladder(
    client, seeded_config, sr_admin_headers
):
    """Reported rather than rejected: a ladder is necessarily unbalanced part-way
    through being edited, and refusing the first edit would make it uneditable."""
    created = client.post(
        "/study_radar/statuses",
        headers=sr_admin_headers,
        json={
            "code": _new_code("extra"),
            "name": "Extra",
            "sequence": 9100,
            "percentage": 7,
        },
    )
    assert created.status_code == 201, created.text
    try:
        check = client.get(
            "/study_radar/statuses/ladder-check", headers=sr_admin_headers
        ).json()
        assert check["is_balanced"] is False
        assert "107" in check["message"]
    finally:
        client.delete(
            f"/study_radar/statuses/{created.json()['id']}", headers=sr_admin_headers
        )


def test_a_status_cannot_link_to_itself(client, seeded_config, sr_admin_headers):
    status_id = _statuses(client, sr_admin_headers)[0]["id"]
    response = client.patch(
        f"/study_radar/statuses/{status_id}",
        headers=sr_admin_headers,
        json={"next_status_id": status_id},
    )
    assert response.status_code == 422, response.text


def test_deleting_a_status_in_use_names_the_activities_blocking_it(
    client, seeded_config, sr_admin_headers
):
    """The FK is RESTRICT, so the database would refuse anyway — but a caller on
    a configuration screen can act on a list of activity codes, and cannot act
    on a constraint name."""
    experimental = _by_code(_statuses(client, sr_admin_headers))["experimental"]
    response = client.delete(
        f"/study_radar/statuses/{experimental['id']}", headers=sr_admin_headers
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert "dosing" in body["details"]["activities"]


def test_deleting_a_status_a_study_is_at_names_the_study_not_a_generic_conflict(
    client, db, seeded_company, seeded_config, sr_admin_headers
):
    """`Study.status_id` is a RESTRICT FK too, and it is not the activities
    check that catches it. Before this was guarded explicitly, a status held
    only by a study (no activity in use) fell through to safe_commit's generic
    "A conflicting record already exists." — which names nothing a caller on
    a configuration screen could act on."""
    from api.v1.study_radar.models import Study

    created = client.post(
        "/study_radar/statuses",
        headers=sr_admin_headers,
        json={"code": _new_code("orphan"), "name": "Orphan Status", "sequence": 9200},
    )
    assert created.status_code == 201, created.text
    status_id = created.json()["id"]

    study = Study(company_id=seeded_company.id, title="Blocks a status delete")
    study.status_id = status_id
    db.add(study)
    db.commit()

    try:
        response = client.delete(
            f"/study_radar/statuses/{status_id}", headers=sr_admin_headers
        )
        assert response.status_code == 409, response.text
        assert "stud" in response.json()["message"].lower()
    finally:
        db.delete(study)
        db.commit()
        client.delete(f"/study_radar/statuses/{status_id}", headers=sr_admin_headers)


# ── Activities ────────────────────────────────────────────────────────────────


def test_the_activity_catalogue_is_seeded(client, seeded_config, sr_admin_headers):
    rows = client.get("/study_radar/activities", headers=sr_admin_headers).json()
    codes = {r["code"] for r in rows}
    assert {"dosing", "necropsy", "archive_study"} <= codes


def test_activities_can_be_filtered_to_one_status(
    client, seeded_config, sr_admin_headers
):
    experimental = _by_code(_statuses(client, sr_admin_headers))["experimental"]
    rows = client.get(
        f"/study_radar/activities?status_id={experimental['id']}",
        headers=sr_admin_headers,
    ).json()
    assert {"dosing", "necropsy"} <= {r["code"] for r in rows}
    assert all(r["status_id"] == experimental["id"] for r in rows)


def test_an_activity_cannot_be_related_to_itself(
    client, seeded_config, sr_admin_headers
):
    activity = client.get("/study_radar/activities", headers=sr_admin_headers).json()[0]
    response = client.patch(
        f"/study_radar/activities/{activity['id']}",
        headers=sr_admin_headers,
        json={"related_activity_id": activity["id"]},
    )
    assert response.status_code == 422, response.text


def test_deleting_an_activity_used_by_a_template_is_refused(
    client, seeded_config, sr_admin_headers
):
    dosing = next(
        r
        for r in client.get("/study_radar/activities", headers=sr_admin_headers).json()
        if r["code"] == "dosing"
    )
    response = client.delete(
        f"/study_radar/activities/{dosing['id']}", headers=sr_admin_headers
    )
    assert response.status_code == 409, response.text


# ── Milestone templates ───────────────────────────────────────────────────────


def test_the_standard_template_is_seeded_with_every_default_activity(
    client, seeded_config, sr_admin_headers
):
    templates = client.get(
        "/study_radar/milestone-templates", headers=sr_admin_headers
    ).json()
    standard = next(t for t in templates if t["code"] == "standard")

    defaults = client.get(
        "/study_radar/activities?default_only=true", headers=sr_admin_headers
    ).json()
    assert len(standard["lines"]) == len(defaults)


def test_template_lines_chain_to_their_predecessor(
    client, seeded_config, sr_admin_headers
):
    """The date cascade walks `previous_activity_id`, so an unchained template
    would generate milestones with no derivable dates."""
    templates = client.get(
        "/study_radar/milestone-templates", headers=sr_admin_headers
    ).json()
    lines = next(t for t in templates if t["code"] == "standard")["lines"]
    ordered = sorted(lines, key=lambda line: line["sequence"])

    assert ordered[0]["previous_activity_id"] is None
    for earlier, later in itertools.pairwise(ordered):
        assert later["previous_activity_id"] == earlier["activity_id"]


def test_a_template_cannot_list_the_same_activity_twice(
    client, seeded_config, sr_admin_headers
):
    """Generated milestones carry UNIQUE (study_id, activity_id); catching the
    duplicate here gives one clear 422 instead of a mid-generation failure."""
    activity = client.get("/study_radar/activities", headers=sr_admin_headers).json()[0]
    response = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": _new_code("tmpl"),
            "name": "Duplicated",
            "lines": [
                {"activity_id": activity["id"]},
                {"activity_id": activity["id"]},
            ],
        },
    )
    assert response.status_code == 422, response.text


def test_a_template_referencing_an_unknown_activity_is_rejected(
    client, seeded_config, sr_admin_headers
):
    response = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": _new_code("tmpl"),
            "name": "Dangling",
            "lines": [{"activity_id": str(uuid.uuid4())}],
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "milestone_template.unknown_activity"


def test_a_template_and_its_lines_are_created_together(
    client, seeded_config, sr_admin_headers
):
    """Spec 9.7 — never partially commit. A template that exists without its
    lines would generate a half-schedule."""
    activities = client.get("/study_radar/activities", headers=sr_admin_headers).json()[
        :3
    ]
    code = _new_code("tmpl")
    created = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": code,
            "name": "Three step",
            "lines": [
                {"activity_id": a["id"], "sequence": i * 10, "duration_days": 2}
                for i, a in enumerate(activities, start=1)
            ],
        },
    )
    assert created.status_code == 201, created.text
    assert len(created.json()["lines"]) == 3


def test_only_one_template_can_be_the_default_for_a_study_type(
    client, seeded_config, sr_admin_headers
):
    """Template selection must be deterministic; two defaults would make the
    choice depend on row order."""
    study_type = client.get(
        "/study_radar/reference-values?domain=study_type", headers=sr_admin_headers
    ).json()[0]
    activity = client.get("/study_radar/activities", headers=sr_admin_headers).json()[0]

    payload = {
        "name": "Default",
        "study_type_id": study_type["id"],
        "is_default_for_type": True,
        "lines": [{"activity_id": activity["id"]}],
    }
    first = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={**payload, "code": _new_code("dflt")},
    )
    assert first.status_code == 201, first.text

    second = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={**payload, "code": _new_code("dflt")},
    )
    assert second.status_code == 409, second.text


def test_a_template_line_cannot_depend_on_its_own_activity(
    client, seeded_config, sr_admin_headers
):
    activity = client.get("/study_radar/activities", headers=sr_admin_headers).json()[0]
    template = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": _new_code("tmpl"),
            "name": "Self dependency",
            "lines": [{"activity_id": activity["id"]}],
        },
    ).json()
    line = template["lines"][0]

    response = client.patch(
        f"/study_radar/milestone-templates/{template['id']}/lines/{line['id']}",
        headers=sr_admin_headers,
        json={"previous_activity_id": activity["id"]},
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("field", ["offset_days_from_previous", "duration_days"])
def test_template_offsets_cannot_be_negative(
    client, seeded_config, sr_admin_headers, field
):
    activity = client.get("/study_radar/activities", headers=sr_admin_headers).json()[0]
    response = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": _new_code("tmpl"),
            "name": "Negative",
            "lines": [{"activity_id": activity["id"], field: -1}],
        },
    )
    assert response.status_code == 422, response.text


def test_deleting_a_template_takes_its_lines_with_it(
    client, seeded_config, sr_admin_headers
):
    activity = client.get("/study_radar/activities", headers=sr_admin_headers).json()[0]
    template = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": _new_code("tmpl"),
            "name": "Disposable",
            "lines": [{"activity_id": activity["id"]}],
        },
    ).json()

    assert (
        client.delete(
            f"/study_radar/milestone-templates/{template['id']}",
            headers=sr_admin_headers,
        ).status_code
        == 204
    )
    assert (
        client.get(
            f"/study_radar/milestone-templates/{template['id']}",
            headers=sr_admin_headers,
        ).status_code
        == 404
    )
