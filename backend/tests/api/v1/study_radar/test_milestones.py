"""Milestones, status derivation and date-change requests (spec 5.1, 5.5).

The derivation rule itself is covered exhaustively and without a database in
``domain/test_status_derivation.py``. What is tested here is the wiring: that
completing a milestone actually moves the study's status, that the sequencing
rule is enforced once rather than three times, and that a date-change request
records who decided what.
"""

import uuid
from datetime import date, timedelta

import pytest

from .conftest import history

TODAY = date(2026, 6, 15)


def _create_study(client, headers, **overrides):
    response = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": "Milestone study", **overrides},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _generate(client, headers, study_id, **body):
    return client.post(
        f"/study_radar/studies/{study_id}/milestones/generate",
        headers=headers,
        json=body,
    )


def _standard_template(client, headers):
    """The template `seed.py` builds from the default activities."""
    listed = client.get("/study_radar/milestone-templates", headers=headers)
    assert listed.status_code == 200, listed.text
    return next(t for t in listed.json() if t["code"] == "standard")


def _assign_study_number(db, study_id):
    """Give a study a number without walking it through the "won" transition.

    Starting/completing a milestone is refused outright for an unnumbered
    study (see test_milestones_require_a_study_number), and most of this
    file's tests exist to exercise start/complete. ``study_number`` is a
    guarded field the API only ever sets as a side effect of reaching "won"
    (``services/numbering.py``), which in turn needs a sale order, costing
    date and numbering parts this file's fixtures don't carry — so it's
    assigned directly here, the same way a test fixture stands in for any
    other precondition it isn't itself testing.
    """
    from api.v1.study_radar.models import Study

    row = db.query(Study).filter(Study.id == uuid.UUID(study_id)).first()
    row.study_number = f"TEST{study_id[:8].upper()}"
    db.commit()
    return row.study_number


def _study_with_milestones(client, headers, db):
    """A study carrying the seeded 'standard' template's milestones.

    Priced with a non-zero base value and given a study number: starting/
    completing a milestone is refused outright for a $0.00 study (see
    test_milestones_require_a_priced_study) or an unnumbered one (see
    test_milestones_require_a_study_number).
    """
    template = _standard_template(client, headers)
    study = _create_study(client, headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"financials": {"base_study_value": "100000.00"}},
    )
    study["study_number"] = _assign_study_number(db, study["id"])
    response = _generate(client, headers, study["id"], template_id=template["id"])
    assert response.status_code == 200, response.text
    return study, response.json()


def _complete(client, headers, study_id, milestone_id, **body):
    return client.post(
        f"/study_radar/studies/{study_id}/milestones/{milestone_id}/complete",
        headers=headers,
        json=body,
    )


# ── Generation ────────────────────────────────────────────────────────────────


def test_a_study_gets_the_templates_milestones(
    client, db, seeded_config, sr_admin_headers
):
    template = _standard_template(client, sr_admin_headers)
    _, milestones = _study_with_milestones(client, sr_admin_headers, db)

    assert len(milestones) == len(template["lines"])
    assert {m["activity_id"] for m in milestones} == {
        line["activity_id"] for line in template["lines"]
    }
    assert all(m["date_actual_completion"] is None for m in milestones)


def test_generating_twice_does_not_duplicate(
    client, db, seeded_config, sr_admin_headers
):
    """The legacy system had no unique constraint on (study, activity), so a
    second run silently doubled the schedule."""
    study, first = _study_with_milestones(client, sr_admin_headers, db)
    again = _generate(client, sr_admin_headers, study["id"])
    assert again.status_code == 200, again.text
    assert len(again.json()) == len(first)


def test_generating_tops_up_after_a_template_gains_a_line(
    client, seeded_config, sr_admin_headers
):
    """Idempotent means "add what is missing", not "refuse if anything exists".

    A template gaining a line after studies have been built from it is the
    ordinary case; the legacy generator had no way to express it.

    Built on a template of its own rather than the seeded one: the seeded
    template is shared module-scoped state, and a test that grows it changes
    the schedule every later test generates.
    """
    activities = client.get("/study_radar/activities", headers=sr_admin_headers).json()
    assert len(activities) >= 3

    template = client.post(
        "/study_radar/milestone-templates",
        headers=sr_admin_headers,
        json={
            "code": f"topup_{uuid.uuid4().hex[:8]}",
            "name": "Top-up template",
            "lines": [
                {"activity_id": activities[0]["id"], "sequence": 10},
                {"activity_id": activities[1]["id"], "sequence": 20},
            ],
        },
    )
    assert template.status_code == 201, template.text
    template = template.json()

    study = _create_study(client, sr_admin_headers)
    first = _generate(client, sr_admin_headers, study["id"], template_id=template["id"])
    assert first.status_code == 200, first.text
    assert len(first.json()) == 2

    line = client.post(
        f"/study_radar/milestone-templates/{template['id']}/lines",
        headers=sr_admin_headers,
        json={"activity_id": activities[2]["id"], "sequence": 30},
    )
    assert line.status_code == 201, line.text

    # No template_id: the first generation recorded which template built this
    # schedule, so a regeneration picks the same one without being told.
    topped_up = _generate(client, sr_admin_headers, study["id"])
    assert topped_up.status_code == 200, topped_up.text
    assert len(topped_up.json()) == 3
    assert activities[2]["id"] in {m["activity_id"] for m in topped_up.json()}


def test_a_study_with_no_template_says_so(client, seeded_config, sr_admin_headers):
    study = _create_study(client, sr_admin_headers)
    response = _generate(client, sr_admin_headers, study["id"])
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "milestone.no_template"


def test_one_milestone_per_activity_is_enforced_by_the_database(
    client, db, seeded_company, seeded_config, sr_admin_headers
):
    """The service is idempotent, but the constraint is the thing that holds
    when an import or a fixture goes around it. The legacy schema had neither."""
    from sqlalchemy.exc import IntegrityError

    from api.v1.study_radar.models import StudyMilestone

    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = milestones[0]

    db.add(
        StudyMilestone(
            company_id=seeded_company.id,
            study_id=uuid.UUID(study["id"]),
            activity_id=uuid.UUID(first["activity_id"]),
            status_id=uuid.UUID(first["status_id"]),
            sequence=1,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


# ── Status derivation (spec 5.1) ──────────────────────────────────────────────


def test_a_study_with_no_milestones_derives_no_status(
    client, seeded_config, sr_admin_headers
):
    study = _create_study(client, sr_admin_headers)
    derived = client.get(
        f"/study_radar/studies/{study['id']}/derived-status", headers=sr_admin_headers
    ).json()
    assert derived["derived_status_id"] is None
    assert derived["in_step"] is True


def test_generating_milestones_puts_the_study_at_the_first_status(
    client, db, seeded_config, sr_admin_headers
):
    """The earliest-sequenced incomplete milestone decides the status."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])

    derived = client.get(
        f"/study_radar/studies/{study['id']}/derived-status", headers=sr_admin_headers
    ).json()
    assert derived["derived_status_id"] == ordered[0]["status_id"]


def test_milestones_require_a_priced_study(client, db, seeded_config, sr_admin_headers):
    """A study worth $0.00 cannot have its milestones started or completed.

    Recognition reads the start/completion dates to decide how much of the
    study's value has been earned -- recording progress against nothing would
    let that computation walk forward against zero.

    Numbered up front so this exercises the value guard specifically, not the
    study-number guard that would otherwise fire first (see
    test_milestones_require_a_study_number).
    """
    template = _standard_template(client, sr_admin_headers)
    study = _create_study(client, sr_admin_headers)
    _assign_study_number(db, study["id"])
    generated = _generate(
        client, sr_admin_headers, study["id"], template_id=template["id"]
    )
    assert generated.status_code == 200, generated.text
    first = sorted(generated.json(), key=lambda m: m["sequence"])[0]

    start = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/start",
        headers=sr_admin_headers,
        json={},
    )
    assert start.status_code == 422, start.text
    assert start.json()["code"] == "milestone.study_has_no_value"

    complete = _complete(
        client, sr_admin_headers, study["id"], first["id"], reason="Test."
    )
    assert complete.status_code == 422, complete.text
    assert complete.json()["code"] == "milestone.study_has_no_value"

    # Pricing the study clears the refusal.
    priced = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "5000.00"}},
    )
    assert priced.status_code == 200, priced.text
    now_allowed = _complete(
        client, sr_admin_headers, study["id"], first["id"], reason="Test."
    )
    assert now_allowed.status_code == 200, now_allowed.text


def test_milestones_require_a_study_number(client, db, seeded_config, sr_admin_headers):
    """A study with no study number cannot have its milestones started or
    completed.

    ``study_number`` is only assigned once a study reaches "won" -- a study
    without one isn't a confirmed piece of work yet, so recording a start or
    completion date against it has nothing real to attach to.

    Priced up front so this exercises the number guard specifically, not the
    value guard above.
    """
    template = _standard_template(client, sr_admin_headers)
    study = _create_study(client, sr_admin_headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "5000.00"}},
    )
    generated = _generate(
        client, sr_admin_headers, study["id"], template_id=template["id"]
    )
    assert generated.status_code == 200, generated.text
    first = sorted(generated.json(), key=lambda m: m["sequence"])[0]

    start = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/start",
        headers=sr_admin_headers,
        json={},
    )
    assert start.status_code == 422, start.text
    assert start.json()["code"] == "milestone.study_has_no_number"

    complete = _complete(
        client, sr_admin_headers, study["id"], first["id"], reason="Test."
    )
    assert complete.status_code == 422, complete.text
    assert complete.json()["code"] == "milestone.study_has_no_number"

    # Numbering the study clears the refusal.
    _assign_study_number(db, study["id"])
    now_allowed = _complete(
        client, sr_admin_headers, study["id"], first["id"], reason="Test."
    )
    assert now_allowed.status_code == 200, now_allowed.text


def test_completing_a_milestone_moves_the_study_on(
    client, db, seeded_config, sr_admin_headers
):
    """The recompute is part of completing, not something a caller remembers.

    The legacy derivation was dead code and ``state`` was maintained by hand
    inside ``write()`` overrides, so a study's status and its milestones drifted
    apart with nothing to notice.
    """
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])

    before = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()["status_id"]
    assert before is None  # generating milestones does not itself move a study

    response = _complete(
        client,
        sr_admin_headers,
        study["id"],
        ordered[0]["id"],
        reason="Test system ordered.",
    )
    assert response.status_code == 200, response.text

    after = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()["status_id"]
    # The second milestone is in the same status, so the study stays there --
    # a status is complete only when every milestone in it is.
    assert after == ordered[1]["status_id"]

    derived = client.get(
        f"/study_radar/studies/{study['id']}/derived-status", headers=sr_admin_headers
    ).json()
    assert derived["derived_status_id"] == after
    assert derived["in_step"] is True


def test_completing_every_milestone_lands_on_the_last_status(
    client, db, seeded_config, sr_admin_headers
):
    """ "If all are complete, the status of the last-sequenced completed one.\" """
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])

    for milestone in ordered:
        response = _complete(
            client,
            sr_admin_headers,
            study["id"],
            milestone["id"],
            reason="Walking the study through.",
        )
        assert response.status_code == 200, response.text

    stored = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()["status_id"]
    assert stored == ordered[-1]["status_id"]

    derived = client.get(
        f"/study_radar/studies/{study['id']}/derived-status", headers=sr_admin_headers
    ).json()
    assert derived["in_step"] is True


def test_completing_a_milestone_logs_the_revenue_change(
    client, db, seeded_config, sr_admin_headers
):
    """Percent complete and recognised revenue move with the status, and the
    audit trail says so -- not just that the status itself changed.

    Completing every milestone (rather than just the first) guarantees the
    derived status actually advances: several activities can share one
    status, and completing only one of them can leave the earliest
    incomplete milestone -- and so the derived status and percent complete
    -- unchanged."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    for milestone in sorted(milestones, key=lambda m: m["sequence"]):
        response = _complete(
            client,
            sr_admin_headers,
            study["id"],
            milestone["id"],
            reason="Walking the study through.",
        )
        assert response.status_code == 200, response.text

    text = history(client, sr_admin_headers, study["id"])
    assert "Revenue updated." in text
    assert "percent_complete:" in text
    assert "revenue_recognized:" in text


def test_reopening_a_milestone_moves_the_status_back(
    client, db, seeded_config, sr_admin_headers
):
    """A completion recorded in error has to be undoable, and the status has to
    follow it back."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])
    for milestone in ordered:
        _complete(
            client,
            sr_admin_headers,
            study["id"],
            milestone["id"],
            reason="Complete.",
        )

    at_end = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()["status_id"]

    reopened = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{ordered[0]['id']}/reopen",
        headers=sr_admin_headers,
        json={"reason": "Completion recorded against the wrong study."},
    )
    assert reopened.status_code == 200, reopened.text

    back = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()["status_id"]
    assert back == ordered[0]["status_id"]
    assert back != at_end


# ── The sequencing rule ───────────────────────────────────────────────────────


def test_work_out_of_order_is_refused(client, db, seeded_config, sr_admin_headers):
    """The legacy rule, written once instead of three times."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])
    late = next(m for m in ordered if m["status_id"] != ordered[0]["status_id"])

    response = _complete(
        client, sr_admin_headers, study["id"], late["id"], reason="Jumping ahead."
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "milestone.previous_statuses_incomplete"


def test_work_out_of_order_can_be_forced(client, db, seeded_config, sr_admin_headers):
    """Out-of-order work genuinely happens. The legacy guard raised with no way
    past it, so people edited the dates directly and it achieved nothing."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])
    late = next(m for m in ordered if m["status_id"] != ordered[0]["status_id"])

    response = _complete(
        client,
        sr_admin_headers,
        study["id"],
        late["id"],
        reason="Instrument freed up early.",
        force=True,
    )
    assert response.status_code == 200, response.text


def test_completion_cannot_precede_the_start(
    client, db, seeded_config, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/start",
        headers=sr_admin_headers,
        json={"on": TODAY.isoformat(), "reason": "Started."},
    )
    response = _complete(
        client,
        sr_admin_headers,
        study["id"],
        first["id"],
        on=(TODAY - timedelta(days=3)).isoformat(),
        reason="Backdated.",
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "milestone.completed_before_started"


def test_completing_something_never_started_records_the_start_too(
    client, db, seeded_config, sr_admin_headers
):
    """Ordinary for one-day activities. Leaving the start blank would put a gap
    in the trail that nobody could later explain."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    completed = _complete(
        client,
        sr_admin_headers,
        study["id"],
        first["id"],
        on=TODAY.isoformat(),
        reason="Done in a morning.",
    ).json()
    assert completed["date_actual_start"] == TODAY.isoformat()
    assert completed["date_actual_completion"] == TODAY.isoformat()


# ── Regulated fields ──────────────────────────────────────────────────────────


def test_completing_a_milestone_needs_no_reason(
    client, db, seeded_config, sr_admin_headers
):
    """Recording that work finished is the ordinary case, not one that needs
    justifying — unlike reopening one (below), which does. `date_actual_start`
    and `date_actual_completion` were dropped from the regulated-fields list
    for the same reason `study_director_id`/`is_glp` were: a reason demanded
    on every ordinary use gets answered with "update" rather than a sentence
    worth reading."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    response = _complete(
        client, sr_admin_headers, study["id"], first["id"], on=TODAY.isoformat()
    )
    assert response.status_code == 200, response.text
    assert response.json()["date_actual_completion"] == TODAY.isoformat()


def test_actual_dates_cannot_be_patched_directly(
    client, db, seeded_config, sr_admin_headers
):
    """They are evidence. Start/complete enforce the ordering rule and
    re-derive the status; a bare PATCH would do neither."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    response = client.patch(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
        json={"date_actual_completion": TODAY.isoformat()},
    )
    assert response.status_code == 422, response.text


def test_an_inverted_estimated_window_is_rejected(
    client, db, seeded_config, sr_admin_headers
):
    """Spec 9.7. A window that ends before it starts is not a schedule."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    response = client.patch(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
        json={
            "date_estimated_start": "2026-07-01",
            "date_estimated_completion": "2026-06-01",
        },
    )
    assert response.status_code == 422, response.text


def test_a_stale_version_is_rejected(client, db, seeded_config, sr_admin_headers):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    client.patch(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
        json={"notes": "First writer", "expected_version": first["version"]},
    )
    second = client.patch(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
        json={"notes": "Second writer", "expected_version": first["version"]},
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "milestone.version_conflict"


def test_a_milestone_with_actuals_cannot_be_deleted(
    client, db, seeded_config, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    _complete(client, sr_admin_headers, study["id"], first["id"], reason="Done.")

    response = client.delete(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}?reason=oops",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "milestone.has_actuals"


# ── The date cascade ──────────────────────────────────────────────────────────


def test_recalculating_gives_every_milestone_a_window(
    client, db, seeded_config, sr_admin_headers
):
    study, _ = _study_with_milestones(client, sr_admin_headers, db)
    response = client.post(
        f"/study_radar/studies/{study['id']}/milestones/recalculate",
        headers=sr_admin_headers,
        json={"start_from": TODAY.isoformat()},
    )
    assert response.status_code == 200, response.text
    for milestone in response.json():
        assert milestone["date_estimated_start"] is not None
        assert milestone["date_estimated_completion"] is not None
        assert (
            milestone["date_estimated_start"] <= milestone["date_estimated_completion"]
        )


def test_recalculating_leaves_started_work_alone(
    client, db, seeded_config, sr_admin_headers
):
    """Dates on work under way are evidence, not a plan to recompute."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    client.patch(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
        json={
            "date_estimated_start": "2026-01-05",
            "date_estimated_completion": "2026-01-09",
        },
    )
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/start",
        headers=sr_admin_headers,
        json={"on": "2026-01-05", "reason": "Started."},
    )

    recalculated = client.post(
        f"/study_radar/studies/{study['id']}/milestones/recalculate",
        headers=sr_admin_headers,
        json={"start_from": TODAY.isoformat()},
    ).json()
    untouched = next(m for m in recalculated if m["id"] == first["id"])
    assert untouched["date_estimated_start"] == "2026-01-05"


# ── Dependencies ──────────────────────────────────────────────────────────────


def test_a_dependency_links_two_milestones(client, db, seeded_config, sr_admin_headers):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])

    created = client.post(
        f"/study_radar/studies/{study['id']}/milestone-dependencies",
        headers=sr_admin_headers,
        json={
            "predecessor_id": ordered[0]["id"],
            "successor_id": ordered[1]["id"],
            "lag_days": 2,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["relation_type"] == "fs"


def test_a_circular_dependency_is_refused(client, db, seeded_config, sr_admin_headers):
    """A cycle would make the date cascade non-terminating."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    ordered = sorted(milestones, key=lambda m: m["sequence"])
    a, b, c = ordered[0], ordered[1], ordered[2]

    for predecessor, successor in ((a, b), (b, c)):
        assert (
            client.post(
                f"/study_radar/studies/{study['id']}/milestone-dependencies",
                headers=sr_admin_headers,
                json={
                    "predecessor_id": predecessor["id"],
                    "successor_id": successor["id"],
                },
            ).status_code
            == 201
        )

    closing = client.post(
        f"/study_radar/studies/{study['id']}/milestone-dependencies",
        headers=sr_admin_headers,
        json={"predecessor_id": c["id"], "successor_id": a["id"]},
    )
    assert closing.status_code == 409, closing.text
    assert closing.json()["code"] == "milestone.dependency_cycle"


def test_a_milestone_cannot_depend_on_itself(
    client, db, seeded_config, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = milestones[0]
    response = client.post(
        f"/study_radar/studies/{study['id']}/milestone-dependencies",
        headers=sr_admin_headers,
        json={"predecessor_id": first["id"], "successor_id": first["id"]},
    )
    assert response.status_code in (409, 422), response.text


# ── Date-change requests (spec 5.5) ───────────────────────────────────────────


def test_a_request_records_who_asked_and_why(
    client, db, seeded_config, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    request = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={
            "requested_estimated_completion": "2026-08-01",
            "reason": "Test system delivery slipped a week.",
        },
    )
    assert request.status_code == 201, request.text
    assert request.json()["status"] == "pending"
    assert request.json()["requested_by_id"]
    assert request.json()["decided_by_id"] is None


def test_a_request_must_ask_for_something(client, db, seeded_config, sr_admin_headers):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = milestones[0]
    response = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={"reason": "No dates given."},
    )
    assert response.status_code == 422, response.text


def test_only_one_request_can_be_open_at_a_time(
    client, db, seeded_config, sr_admin_headers
):
    """Two people asking for different dates leaves an approver no way to know
    which they are agreeing to."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    url = (
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}"
        "/date-change-requests"
    )
    body = {"requested_estimated_completion": "2026-08-01", "reason": "Slipped."}

    assert client.post(url, headers=sr_admin_headers, json=body).status_code == 201
    second = client.post(url, headers=sr_admin_headers, json=body)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "change_request.already_open"


def test_approving_applies_the_dates_and_keeps_the_record(
    client, db, seeded_config, sr_admin_headers
):
    """The legacy approve copied the dates across and blanked the fields, so
    afterwards nothing said a request had ever existed."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    request = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={
            "requested_estimated_start": "2026-07-20",
            "requested_estimated_completion": "2026-08-01",
            "reason": "Delivery slipped.",
        },
    ).json()

    approved = client.post(
        f"/study_radar/date-change-requests/{request['id']}/approve",
        headers=sr_admin_headers,
        json={"note": "Agreed with the sponsor."},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["decided_by_id"]
    assert approved.json()["decided_at"]

    milestone = client.get(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
    ).json()
    assert milestone["date_estimated_start"] == "2026-07-20"
    assert milestone["date_estimated_completion"] == "2026-08-01"
    assert milestone["open_change_request"] is None


def test_the_requesters_reason_reaches_the_studys_history(
    client, db, seeded_config, sr_admin_headers
):
    """So the history says why the date moved without anyone opening
    the request."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    request = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={
            "requested_estimated_completion": "2026-08-01",
            "reason": "Sponsor delayed the test article.",
        },
    ).json()
    client.post(
        f"/study_radar/date-change-requests/{request['id']}/approve",
        headers=sr_admin_headers,
        json={},
    )

    text = history(client, sr_admin_headers, study["id"])
    assert "Sponsor delayed the test article." in text


def test_a_rejection_is_recorded_rather_than_vanishing(
    client, db, seeded_config, sr_admin_headers
):
    """The legacy shape could not express a refusal — it looked identical to a
    request never made."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    before = client.get(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
    ).json()

    request = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={"requested_estimated_completion": "2026-12-01", "reason": "Slipping."},
    ).json()

    rejected = client.post(
        f"/study_radar/date-change-requests/{request['id']}/reject",
        headers=sr_admin_headers,
        json={"note": "The sponsor's deadline has not moved."},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["decision_note"] == "The sponsor's deadline has not moved."

    after = client.get(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
    ).json()
    assert after["date_estimated_completion"] == before["date_estimated_completion"]

    # And the refusal is still on file.
    listed = client.get(
        f"/study_radar/studies/{study['id']}/date-change-requests?status=rejected",
        headers=sr_admin_headers,
    ).json()
    assert request["id"] in {r["id"] for r in listed}


def test_a_rejection_needs_a_reason(client, db, seeded_config, sr_admin_headers):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    request = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={"requested_estimated_completion": "2026-12-01", "reason": "Slipping."},
    ).json()

    response = client.post(
        f"/study_radar/date-change-requests/{request['id']}/reject",
        headers=sr_admin_headers,
        json={},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "change_request.note_required"


def test_a_decided_request_cannot_be_decided_again(
    client, db, seeded_config, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    request = client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={"requested_estimated_completion": "2026-08-01", "reason": "Slipped."},
    ).json()

    client.post(
        f"/study_radar/date-change-requests/{request['id']}/approve",
        headers=sr_admin_headers,
        json={},
    )
    again = client.post(
        f"/study_radar/date-change-requests/{request['id']}/reject",
        headers=sr_admin_headers,
        json={"note": "Changed my mind."},
    )
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "change_request.already_decided"


def test_the_open_request_is_visible_on_the_milestone(
    client, db, seeded_config, sr_admin_headers
):
    """A read-only projection. The legacy equivalents were writable fields,
    which is how a requested date could be applied with nobody approving it."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/date-change-requests",
        headers=sr_admin_headers,
        json={"requested_estimated_completion": "2026-08-01", "reason": "Slipped."},
    )

    milestone = client.get(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
        headers=sr_admin_headers,
    ).json()
    assert milestone["open_change_request"] is not None
    assert milestone["open_change_request"]["reason"] == "Slipped."


# ── Permissions ───────────────────────────────────────────────────────────────


def test_a_technician_may_record_actuals_but_not_reshape_the_schedule(
    client, db, seeded_config, sr_technician_headers, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = sorted(milestones, key=lambda m: m["sequence"])[0]

    assert (
        _complete(
            client,
            sr_technician_headers,
            study["id"],
            first["id"],
            reason="Bench work done.",
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/study_radar/studies/{study['id']}/milestones/{first['id']}",
            headers=sr_technician_headers,
            json={"sequence": 1},
        ).status_code
        == 403
    )


def test_deleting_a_milestone_needs_its_own_verb(
    client, db, seeded_config, sr_coordinator_headers, sr_admin_headers
):
    """The legacy system had a whole group for this one action."""
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    first = milestones[0]
    response = client.delete(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}?reason=spare",
        headers=sr_coordinator_headers,
    )
    assert response.status_code == 403


def test_the_delete_add_on_stacks_on_a_base_role(
    client, db, seeded_config, sr_coordinator_with_delete_headers, sr_admin_headers
):
    study, milestones = _study_with_milestones(client, sr_admin_headers, db)
    spare = milestones[-1]
    response = client.delete(
        f"/study_radar/studies/{study['id']}/milestones/{spare['id']}?reason=Not+needed",
        headers=sr_coordinator_with_delete_headers,
    )
    assert response.status_code == 204, response.text


# ── Calendar ──────────────────────────────────────────────────────────────────


def test_the_calendar_returns_milestones_in_a_window(
    client, db, seeded_config, sr_admin_headers
):
    study, _ = _study_with_milestones(client, sr_admin_headers, db)
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/recalculate",
        headers=sr_admin_headers,
        json={"start_from": TODAY.isoformat()},
    )

    entries = client.get(
        f"/study_radar/milestones/calendar?study_id={study['id']}",
        headers=sr_admin_headers,
    )
    assert entries.status_code == 200, entries.text
    assert len(entries.json()) > 0
