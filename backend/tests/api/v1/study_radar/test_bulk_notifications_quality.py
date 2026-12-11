"""Bulk operations, notifications and data quality (spec 5.6, 9.8, 9.10).

Three things the legacy module could not do, and one it did badly:

* No bulk operation existed at all — mass edits were done by hand, or through a
  server action that wrote directly and left nothing behind.
* The notification cron ran **every minute**, scanned every milestone in the
  database, hardcoded a 10-day buffer over the configured ones, and recorded
  nothing about whether a message was sent.
* Nothing could answer "is any of this configured wrongly" until a number came
  out wrong.
"""

from datetime import date, timedelta
from decimal import Decimal

from .conftest import history

AS_OF = date(2026, 6, 15)


def _study(client, headers, sponsor_partner=None, *, title="Bulk study"):
    payload = {"title": title}
    if sponsor_partner is not None:
        payload["sponsor_id"] = str(sponsor_partner.id)
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _with_milestones(client, headers, study_id, *, start_from="2026-07-01"):
    template = next(
        t
        for t in client.get("/study_radar/milestone-templates", headers=headers).json()
        if t["code"] == "standard"
    )
    client.post(
        f"/study_radar/studies/{study_id}/milestones/generate",
        headers=headers,
        json={"template_id": template["id"]},
    )
    recalculated = client.post(
        f"/study_radar/studies/{study_id}/milestones/recalculate",
        headers=headers,
        json={"start_from": start_from},
    )
    assert recalculated.status_code == 200, recalculated.text
    return recalculated.json()


def _preview(client, headers, kind, params, reason="Bulk edit."):
    return client.post(
        "/study_radar/bulk-operations/preview",
        headers=headers,
        json={"kind": kind, "params": params, "reason": reason},
    )


# ── The named guard (spec 9.8) ────────────────────────────────────────────────


def test_bulk_update_never_uses_core_update():
    """The named regression test.

    ``query(...).update({...})`` is the obvious shortcut for a bulk edit and it
    bypasses the ORM's attribute history entirely, so Chatter's tracking
    listener never sees the change. The whole point of a bulk operation being
    recorded is that it leaves the history a hand edit would, so the services
    package is checked for it.
    """
    import io
    import pathlib
    import re
    import tokenize

    # Derived from this file's own location rather than pinned to the Docker
    # dev container's mount point (`/app/...`) — the hardcoded path only ever
    # existed there, so this check passed locally and failed unconditionally
    # in CI, which checks the repo out somewhere else entirely.
    backend_root = pathlib.Path(__file__).resolve().parents[4]
    services = backend_root / "app" / "api" / "v1" / "study_radar" / "services"
    assert services.is_dir(), "the services package should be where we think"

    # `.update(` on a Query or a Session -- not on a dict, which is a different
    # method with the same name and is perfectly fine.
    offender = re.compile(r"(?:query|session|db).*\)\s*\.update\(")

    def code_lines(source: str) -> dict[int, str]:
        """The file with its strings and comments blanked out.

        Tokenizing rather than skipping lines that look like comments: the bulk
        service's own docstrings quote the forbidden call to explain why it is
        forbidden, and a naive grep flags its own explanation.
        """
        lines = dict(enumerate(source.splitlines(), start=1))
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type not in (tokenize.STRING, tokenize.COMMENT):
                continue
            for number in range(token.start[0], token.end[0] + 1):
                lines[number] = ""
        return lines

    problems = []
    for path in sorted(services.rglob("*.py")):
        for number, line in code_lines(path.read_text(encoding="utf-8")).items():
            if offender.search(line):
                problems.append(f"{path.name}:{number}: {line.strip()}")

    assert not problems, (
        "Core bulk UPDATE found in study_radar/services — it bypasses ORM "
        "attribute history, so the change would be invisible to the study's "
        "history:\n" + "\n".join(problems)
    )


# ── Preview and apply ─────────────────────────────────────────────────────────


def test_a_preview_writes_nothing(client, seeded_config, sr_admin_headers):
    """The plan is a promise about what would change, not a change."""
    study = _study(client, sr_admin_headers)
    milestones = _with_milestones(client, sr_admin_headers, study["id"])
    before = milestones[0]["date_estimated_start"]

    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 7},
    )
    assert preview.status_code == 201, preview.text
    assert preview.json()["status"] == "previewed"
    assert preview.json()["affected_count"] > 0
    assert preview.json()["batch_id"]

    after = client.get(
        f"/study_radar/studies/{study['id']}/milestones", headers=sr_admin_headers
    ).json()
    assert after[0]["date_estimated_start"] == before


def test_the_plan_says_what_each_row_would_become(
    client, seeded_config, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"], start_from="2026-07-01")

    plan = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 7},
    ).json()["plan"]

    entry = plan[0]
    shift = entry["changes"]["date_estimated_start"]
    assert date.fromisoformat(shift["to"]) - date.fromisoformat(shift["from"]) == (
        timedelta(days=7)
    )


def test_applying_writes_exactly_what_the_preview_showed(
    client, seeded_config, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"])

    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 14},
    ).json()
    planned = {
        entry["id"]: entry["changes"]["date_estimated_start"]["to"]
        for entry in preview["plan"]
        if "date_estimated_start" in entry["changes"]
    }

    applied = client.post(
        f"/study_radar/bulk-operations/{preview['id']}/apply", headers=sr_admin_headers
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied"
    assert applied.json()["applied_by_id"]
    assert applied.json()["applied_at"]

    after = {
        m["id"]: m["date_estimated_start"]
        for m in client.get(
            f"/study_radar/studies/{study['id']}/milestones", headers=sr_admin_headers
        ).json()
    }
    for milestone_id, expected in planned.items():
        assert after[milestone_id] == expected


def test_a_batch_is_recorded_as_one_event(client, seeded_config, sr_admin_headers):
    """ "What did that bulk edit do" should be one thing to read, not forty.

    The batch id travels on the note, so the operation record and the study's
    history can still be tied to each other."""
    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"])

    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 3},
    ).json()
    applied = client.post(
        f"/study_radar/bulk-operations/{preview['id']}/apply", headers=sr_admin_headers
    ).json()

    text = history(client, sr_admin_headers, study["id"])
    assert "Bulk operation" in text
    assert applied["batch_id"] in text


def test_a_bulk_edit_leaves_the_same_history_a_hand_edit_would(
    client, seeded_config, sr_admin_headers
):
    """The reason `setattr` is used rather than a Core UPDATE."""
    study = _study(client, sr_admin_headers)
    milestones = _with_milestones(client, sr_admin_headers, study["id"])
    target = milestones[0]

    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"milestone_ids": [target["id"]], "days": 5},
        reason="Sponsor pushed the start date.",
    ).json()
    client.post(
        f"/study_radar/bulk-operations/{preview['id']}/apply", headers=sr_admin_headers
    )

    text = history(client, sr_admin_headers, study["id"])
    assert "date_estimated_start" in text
    assert "Sponsor pushed the start date." in text


def test_actual_dates_are_never_shifted(client, db, seeded_config, sr_admin_headers):
    """Those dates are evidence of what happened. A bulk edit is not the place
    to rewrite them."""
    import uuid

    from api.v1.study_radar.models import Study

    study = _study(client, sr_admin_headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "10000.00"}},
    )
    # Completing a milestone below also requires a study number -- assigned
    # directly via the ORM since it's a guarded field (see
    # test_milestones.py::_assign_study_number for why).
    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    row.study_number = f"TEST{study['id'][:8].upper()}"
    db.commit()
    milestones = _with_milestones(client, sr_admin_headers, study["id"])
    first = sorted(milestones, key=lambda m: m["sequence"])[0]
    client.post(
        f"/study_radar/studies/{study['id']}/milestones/{first['id']}/complete",
        headers=sr_admin_headers,
        json={"reason": "Done."},
    )

    plan = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 7},
    ).json()["plan"]
    assert first["id"] not in {entry["id"] for entry in plan}


def test_a_shift_of_zero_days_is_refused(client, seeded_config, sr_admin_headers):
    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"])
    response = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 0},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "bulk.no_change"


def test_an_applied_batch_cannot_be_applied_twice(
    client, seeded_config, sr_admin_headers
):
    """Otherwise a 14-day shift becomes 28."""
    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"])
    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 14},
    ).json()

    url = f"/study_radar/bulk-operations/{preview['id']}/apply"
    assert client.post(url, headers=sr_admin_headers).status_code == 200
    second = client.post(url, headers=sr_admin_headers)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "bulk.already_decided"


def test_a_cancelled_preview_cannot_be_applied(client, seeded_config, sr_admin_headers):
    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"])
    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 2},
    ).json()

    cancelled = client.post(
        f"/study_radar/bulk-operations/{preview['id']}/cancel", headers=sr_admin_headers
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    response = client.post(
        f"/study_radar/bulk-operations/{preview['id']}/apply", headers=sr_admin_headers
    )
    assert response.status_code == 409


def test_a_stale_preview_is_refused(client, db, seeded_config, sr_admin_headers):
    """Applying an hour-old plan would write values computed against a world
    that has moved."""
    import uuid as uuid_module
    from datetime import UTC, datetime

    from api.v1.study_radar.models import BulkOperation

    study = _study(client, sr_admin_headers)
    _with_milestones(client, sr_admin_headers, study["id"])
    preview = _preview(
        client,
        sr_admin_headers,
        "milestone_date_shift",
        {"study_ids": [study["id"]], "days": 2},
    ).json()

    row = (
        db.query(BulkOperation)
        .filter(BulkOperation.id == uuid_module.UUID(preview["id"]))
        .first()
    )
    row.previewed_at = datetime.now(UTC) - timedelta(hours=2)
    db.commit()

    response = client.post(
        f"/study_radar/bulk-operations/{preview['id']}/apply", headers=sr_admin_headers
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "bulk.preview_expired"


def test_state_cannot_be_changed_in_bulk(client, seeded_config, sr_admin_headers):
    """`PATCH /studies/{id}/state` is the only way a study moves. A bulk path
    around it would be a second, unguarded one."""
    study = _study(client, sr_admin_headers)
    response = _preview(
        client,
        sr_admin_headers,
        "study_field_update",
        {"study_ids": [study["id"]], "field": "state", "value": "completed"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "bulk.field_not_allowed"


def test_an_allowed_study_field_updates_in_bulk(
    client, seeded_config, sr_admin_headers, db
):
    from api.v1.users.models import User

    user_id = str(db.query(User.id).first()[0])
    first = _study(client, sr_admin_headers, title="A")
    second = _study(client, sr_admin_headers, title="B")

    preview = _preview(
        client,
        sr_admin_headers,
        "study_field_update",
        {
            "study_ids": [first["id"], second["id"]],
            "field": "study_coordinator_id",
            "value": user_id,
        },
    ).json()
    assert preview["affected_count"] == 2

    client.post(
        f"/study_radar/bulk-operations/{preview['id']}/apply", headers=sr_admin_headers
    )
    for study in (first, second):
        after = client.get(
            f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
        ).json()
        assert after["study_coordinator_id"] == user_id


def test_bulk_operations_need_their_own_verb(
    client, seeded_config, sr_coordinator_headers
):
    response = _preview(
        client, sr_coordinator_headers, "milestone_date_shift", {"days": 1}
    )
    assert response.status_code == 403


# ── Notifications (spec 5.6) ──────────────────────────────────────────────────


def _subscribe(client, headers, notification_type, *, study_id=None, active=True):
    return client.put(
        "/study_radar/notifications/subscriptions",
        headers=headers,
        json={
            "notification_type": notification_type,
            "study_id": study_id,
            "is_active": active,
        },
    )


def test_a_subscription_can_be_turned_on_and_off(
    client, seeded_config, sr_admin_headers
):
    """The legacy arrangement had no opt-out: the only way to stop the messages
    was to be removed from the study."""
    on = _subscribe(client, sr_admin_headers, "milestone_start_due")
    assert on.status_code == 200, on.text
    assert on.json()["is_active"] is True

    off = _subscribe(client, sr_admin_headers, "milestone_start_due", active=False)
    assert off.status_code == 200, off.text
    assert off.json()["is_active"] is False
    # Upserted, not duplicated: subscribing twice is the same intent.
    assert off.json()["id"] == on.json()["id"]


def test_the_sweep_queues_a_notice_for_work_coming_due(
    client, seeded_config, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    # The seeded activities carry a 10-day notice period, so a milestone
    # starting in five days is inside it.
    _with_milestones(
        client,
        sr_admin_headers,
        study["id"],
        start_from=(AS_OF + timedelta(days=5)).isoformat(),
    )
    _subscribe(client, sr_admin_headers, "milestone_start_due")

    swept = client.post(
        "/study_radar/notifications/sweep",
        headers=sr_admin_headers,
        json={"as_of": AS_OF.isoformat()},
    )
    assert swept.status_code == 200, swept.text
    assert swept.json()["queued"] > 0

    deliveries = client.get(
        f"/study_radar/notifications/deliveries?study_id={study['id']}",
        headers=sr_admin_headers,
    ).json()
    assert deliveries
    assert any(d["notification_type"] == "milestone_start_due" for d in deliveries)


def test_the_sweep_is_idempotent(client, seeded_config, sr_admin_headers):
    """The named fix. The legacy cron ran every minute with nothing to stop it
    reconsidering the same milestone forever."""
    study = _study(client, sr_admin_headers)
    _with_milestones(
        client,
        sr_admin_headers,
        study["id"],
        start_from=(AS_OF + timedelta(days=5)).isoformat(),
    )
    _subscribe(client, sr_admin_headers, "milestone_start_due")

    body = {"as_of": AS_OF.isoformat()}
    first = client.post(
        "/study_radar/notifications/sweep", headers=sr_admin_headers, json=body
    ).json()
    assert first["queued"] > 0

    second = client.post(
        "/study_radar/notifications/sweep", headers=sr_admin_headers, json=body
    ).json()
    assert second["queued"] == 0

    third = client.post(
        "/study_radar/notifications/sweep", headers=sr_admin_headers, json=body
    ).json()
    assert third["queued"] == 0


def test_a_milestone_with_nobody_to_tell_is_recorded_not_retried(
    client, seeded_config, sr_admin_headers
):
    """The legacy cron's worst behaviour: with no recipients it wrote no
    ``date_notified_*``, so it reconsidered the same row every minute for the
    life of the record."""
    study = _study(client, sr_admin_headers)
    _with_milestones(
        client,
        sr_admin_headers,
        study["id"],
        start_from=(AS_OF + timedelta(days=5)).isoformat(),
    )
    # Nobody subscribed, and the study has no director or coordinator.

    body = {"as_of": AS_OF.isoformat()}
    first = client.post(
        "/study_radar/notifications/sweep", headers=sr_admin_headers, json=body
    ).json()
    assert first["queued"] > 0

    deliveries = client.get(
        f"/study_radar/notifications/deliveries?study_id={study['id']}&state=no_recipients",
        headers=sr_admin_headers,
    ).json()
    assert deliveries, "the absence of a recipient is itself recorded"

    second = client.post(
        "/study_radar/notifications/sweep", headers=sr_admin_headers, json=body
    ).json()
    assert second["queued"] == 0


def test_a_far_off_milestone_is_not_notified_yet(
    client, seeded_config, sr_admin_headers
):
    """The notice period comes from the activity. The legacy cron hardcoded 10
    days and left those fields doing nothing."""
    study = _study(client, sr_admin_headers)
    _with_milestones(
        client,
        sr_admin_headers,
        study["id"],
        start_from=(AS_OF + timedelta(days=200)).isoformat(),
    )
    _subscribe(client, sr_admin_headers, "milestone_start_due")

    client.post(
        "/study_radar/notifications/sweep",
        headers=sr_admin_headers,
        json={"as_of": AS_OF.isoformat()},
    )

    # Scoped to this study: the sweep is tenant-wide, so its total count says
    # nothing about whether *these* milestones were notified.
    deliveries = client.get(
        f"/study_radar/notifications/deliveries?study_id={study['id']}",
        headers=sr_admin_headers,
    ).json()
    assert deliveries == []


def test_overdue_work_is_told_apart_from_work_coming_due(
    client, seeded_config, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    _with_milestones(
        client,
        sr_admin_headers,
        study["id"],
        start_from=(AS_OF - timedelta(days=5)).isoformat(),
    )
    _subscribe(client, sr_admin_headers, "milestone_overdue")

    client.post(
        "/study_radar/notifications/sweep",
        headers=sr_admin_headers,
        json={"as_of": AS_OF.isoformat()},
    )
    deliveries = client.get(
        f"/study_radar/notifications/deliveries?study_id={study['id']}",
        headers=sr_admin_headers,
    ).json()
    assert any(d["notification_type"] == "milestone_overdue" for d in deliveries)


def test_the_delivery_log_says_what_happened_to_each_message(
    client, seeded_config, sr_admin_headers
):
    """The legacy cron fired and forgot, so "was the study director actually
    told" had no answer."""
    study = _study(client, sr_admin_headers)
    _with_milestones(
        client,
        sr_admin_headers,
        study["id"],
        start_from=(AS_OF + timedelta(days=5)).isoformat(),
    )
    _subscribe(client, sr_admin_headers, "milestone_start_due")
    client.post(
        "/study_radar/notifications/sweep",
        headers=sr_admin_headers,
        json={"as_of": AS_OF.isoformat()},
    )

    deliveries = client.get(
        f"/study_radar/notifications/deliveries?study_id={study['id']}",
        headers=sr_admin_headers,
    ).json()
    row = deliveries[0]
    assert row["subject"]
    assert row["state"] in ("pending", "sent", "failed", "no_recipients")
    assert row["attempts"] >= 0
    assert "last_error" in row


# ── Data quality (spec 9.10) ──────────────────────────────────────────────────


def _check(client, headers, code):
    checks = client.get("/study_radar/data-quality", headers=headers)
    assert checks.status_code == 200, checks.text
    return next(c for c in checks.json() if c["code"] == code)


def test_every_check_reports_rows_not_just_a_count(
    client, seeded_config, sr_admin_headers
):
    """ "You have 14 problems" is a worse answer than a list somebody can work
    through."""
    checks = client.get("/study_radar/data-quality", headers=sr_admin_headers).json()
    assert len(checks) == 5
    for check in checks:
        assert check["severity"] in ("error", "warning")
        assert check["explanation"]
        assert check["count"] == len(check["rows"])


def test_errors_are_listed_before_warnings(client, seeded_config, sr_admin_headers):
    """A screen that buries "every study is mis-billed" under a list of untidy
    dates is a screen nobody acts on."""
    checks = client.get("/study_radar/data-quality", headers=sr_admin_headers).json()
    severities = [c["severity"] for c in checks]
    assert severities == sorted(severities, key=lambda s: s != "error")


def test_the_seeded_ladders_are_balanced(client, seeded_config, sr_admin_headers):
    assert _check(client, sr_admin_headers, "status_ladder_unbalanced")["count"] == 0
    assert _check(client, sr_admin_headers, "billing_ladder_unbalanced")["count"] == 0


def test_a_study_with_a_value_but_no_billing_is_reported(
    client, seeded_config, sr_admin_headers, sponsor_partner
):
    """These will never appear on the invoice queue, so the work is done and
    nobody is billed."""
    study = _study(client, sr_admin_headers, sponsor_partner, title="Unbilled")
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"financials": {"base_study_value": "50000.00"}},
    )

    check = _check(client, sr_admin_headers, "studies_without_billing")
    mine = [r for r in check["rows"] if r["study_id"] == study["id"]]
    assert mine
    assert Decimal(mine[0]["study_value"]) == Decimal("50000.00")

    client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_admin_headers,
        json={},
    )
    after = _check(client, sr_admin_headers, "studies_without_billing")
    assert study["id"] not in {r["study_id"] for r in after["rows"]}


def test_an_unbalanced_status_ladder_is_reported(
    client, seeded_config, sr_admin_headers
):
    """If the percentages sum to 90, every study recognises 90% of its value at
    completion and the rest never arrives."""
    statuses = client.get("/study_radar/statuses", headers=sr_admin_headers).json()
    victim = next(s for s in statuses if Decimal(s["percentage"]) > 0)
    original = victim["percentage"]

    client.patch(
        f"/study_radar/statuses/{victim['id']}",
        headers=sr_admin_headers,
        json={"percentage": str(Decimal(original) + Decimal("5"))},
    )
    try:
        check = _check(client, sr_admin_headers, "status_ladder_unbalanced")
        assert check["count"] == 1
        assert check["severity"] == "error"
        assert Decimal(check["rows"][0]["difference"]) == Decimal("5")
    finally:
        client.patch(
            f"/study_radar/statuses/{victim['id']}",
            headers=sr_admin_headers,
            json={"percentage": original},
        )


def test_data_quality_is_readable_by_anyone_who_can_read(
    client, seeded_config, sr_guest_headers
):
    """Noticing a misconfiguration should not require permission to fix it."""
    response = client.get("/study_radar/data-quality", headers=sr_guest_headers)
    assert response.status_code == 200
