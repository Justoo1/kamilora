"""Report runs, snapshots and saved views (spec 7, 9.2, 9.6).

The legacy reports built entire workbooks inside the request. The Master Study
Schedule timed out often enough that people stopped running it, which is also
why nobody noticed it had been broken for months — it called a method that was
commented out.

Two properties carry this phase, and both are tested by name:

* **Reproducibility.** The same report and the same as-of date produce
  byte-identical output, because no builder can read the clock.
* **Snapshots freeze.** A filed figure keeps saying what it said, even after the
  study it describes has moved on.
"""

import hashlib
from datetime import date
from decimal import Decimal

import pytest

from tests.helpers.routes import route_paths

AS_OF = date(2026, 6, 15)


def _study(
    client, headers, sponsor_partner, db, *, title="Report study", value="90000.00"
):
    """A priced, numbered study. Numbered directly via the ORM rather than
    walked through "won" -- see test_revenue.py::_study_ready_to_bill for why."""
    import uuid

    from api.v1.study_radar.models import Study

    study = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": title, "sponsor_id": str(sponsor_partner.id)},
    )
    assert study.status_code == 201, study.text
    study = study.json()

    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    row.study_number = f"TEST{study['id'][:8].upper()}"
    db.commit()
    study["study_number"] = row.study_number

    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"financials": {"base_study_value": value}},
    )
    return study


def _with_milestones(client, headers, study_id, *, complete_first_status=True):
    """Give a study a schedule, and optionally walk it out of its first status."""
    template = next(
        t
        for t in client.get("/study_radar/milestone-templates", headers=headers).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study_id}/milestones/generate",
        headers=headers,
        json={"template_id": template["id"]},
    ).json()

    if complete_first_status:
        ordered = sorted(milestones, key=lambda m: m["sequence"])
        first_status = ordered[0]["status_id"]
        for milestone in ordered:
            if milestone["status_id"] != first_status:
                break
            client.post(
                f"/study_radar/studies/{study_id}/milestones/{milestone['id']}/complete",
                headers=headers,
                json={"reason": "Work done."},
            )
    return milestones


def _run(client, headers, report_type, **params):
    """Queue and execute one report inline, returning the finished run."""
    response = client.post(
        "/study_radar/reports/runs",
        headers=headers,
        json={
            "report_type": report_type,
            "params": {"as_of_date": AS_OF.isoformat(), **params},
            "run_now": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _artifact(client, headers, run_id) -> bytes:
    response = client.get(
        f"/study_radar/reports/runs/{run_id}/download", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.content


# ── Queueing and the as-of date (spec 9.6) ────────────────────────────────────


def test_a_run_without_an_as_of_date_is_refused(
    client, seeded_config, sr_admin_headers
):
    """The one rule that makes every report here reproducible.

    Defaulting it to today would let the same report disagree with itself when
    run twice across a period end — which is exactly when finance runs them.
    """
    response = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={"report_type": "wip_deferred_revenue", "params": {}},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "report.as_of_date_required"


def test_a_malformed_as_of_date_is_refused(client, seeded_config, sr_admin_headers):
    response = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={
            "report_type": "wip_deferred_revenue",
            "params": {"as_of_date": "15/06/2026"},
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "report.as_of_date_invalid"


def test_a_queued_run_starts_pending_with_no_artifact(
    client, seeded_config, sr_admin_headers
):
    response = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={
            "report_type": "wip_deferred_revenue",
            "params": {"as_of_date": AS_OF.isoformat()},
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"
    assert response.json()["has_artifact"] is False
    assert response.json()["requested_by_id"]


def test_a_multi_sheet_report_refuses_csv(client, seeded_config, sr_admin_headers):
    """CSV holds one table. Offering it for a report whose answer is the delta
    sheets would silently drop most of it."""
    response = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={
            "report_type": "not_on_prior_run",
            "params": {"as_of_date": AS_OF.isoformat()},
            "output_format": "csv",
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "report.format_loses_data"


# ── Running ───────────────────────────────────────────────────────────────────


def test_a_run_produces_a_downloadable_artifact(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])

    run = _run(client, sr_finance_headers, "wip_deferred_revenue")
    assert run["status"] == "succeeded", run.get("error_message")
    assert run["has_artifact"] is True
    assert run["finished_at"]
    assert run["row_count"] >= 1

    payload = _artifact(client, sr_finance_headers, run["id"])
    # XLSX is a zip; the magic bytes are enough to say the artifact round-tripped
    # through core/storage.py without parsing the whole workbook.
    assert payload[:2] == b"PK"
    assert len(payload) > 1000


def test_the_same_as_of_date_twice_gives_identical_bytes(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The named reproducibility test (spec 9.6).

    Byte-identical, not merely equal in the numbers: a builder that read the
    clock for a footer or a filename would fail here, which is the point.
    """
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])

    first = _run(client, sr_finance_headers, "master_study_schedule")
    second = _run(client, sr_finance_headers, "master_study_schedule")

    assert first["id"] != second["id"]
    assert (
        hashlib.sha256(_artifact(client, sr_finance_headers, first["id"])).hexdigest()
        == hashlib.sha256(
            _artifact(client, sr_finance_headers, second["id"])
        ).hexdigest()
    )


def test_a_failing_report_leaves_the_run_failed_with_a_reason(
    client, seeded_config, sr_admin_headers
):
    """A report that fails silently is worse than one that fails loudly —
    somebody files the missing number as zero.

    The study financial report needs a `study_id`; omitting it makes the builder
    raise, which is a realistic failure rather than a contrived one.
    """
    response = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={
            "report_type": "study_financial",
            "params": {"as_of_date": AS_OF.isoformat()},
            "run_now": True,
        },
    )
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "failed"
    assert run["error_message"]
    assert run["finished_at"]
    assert run["has_artifact"] is False


def test_downloading_a_failed_run_says_so(client, seeded_config, sr_admin_headers):
    run = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={
            "report_type": "study_financial",
            "params": {"as_of_date": AS_OF.isoformat()},
            "run_now": True,
        },
    ).json()

    response = client.get(
        f"/study_radar/reports/runs/{run['id']}/download", headers=sr_admin_headers
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "report.no_artifact"


def test_a_succeeded_run_cannot_be_re_executed(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Re-running a filed result would replace the answer an inspector was
    given. Queue a new run instead."""
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])
    run = _run(client, sr_finance_headers, "wip_deferred_revenue")

    response = client.post(
        f"/study_radar/reports/runs/{run['id']}/execute", headers=sr_finance_headers
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "report.already_run"


def test_a_failed_run_can_be_re_executed(client, seeded_config, sr_admin_headers):
    """Unlike a succeeded one: nothing was filed, so there is nothing to
    overwrite. A run that failed on bad params can be fixed and tried again."""
    run = client.post(
        "/study_radar/reports/runs",
        headers=sr_admin_headers,
        json={
            "report_type": "study_financial",
            "params": {"as_of_date": AS_OF.isoformat()},
            "run_now": True,
        },
    ).json()
    assert run["status"] == "failed"

    # Still refused for the same missing `study_id`, but the point is that the
    # endpoint accepts the attempt rather than 409-ing on the status.
    again = client.post(
        f"/study_radar/reports/runs/{run['id']}/execute", headers=sr_admin_headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "failed"


# ── Snapshots (spec 9.2) ──────────────────────────────────────────────────────


def test_a_wip_run_files_a_snapshot_per_study(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])

    run = _run(client, sr_finance_headers, "wip_deferred_revenue")
    snapshots = client.get(
        f"/study_radar/reports/runs/{run['id']}/snapshots", headers=sr_finance_headers
    )
    assert snapshots.status_code == 200, snapshots.text

    mine = [s for s in snapshots.json() if s["study_id"] == study["id"]]
    assert len(mine) == 1
    assert mine[0]["as_of_date"] == AS_OF.isoformat()
    assert Decimal(mine[0]["revenue_recognized"]) > Decimal("0")
    assert mine[0]["frozen_at"]


def test_a_snapshot_keeps_saying_what_it_said(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The named freezing test.

    An inspector asking what the March report said must get March's answer, not
    a recomputation against today's milestone dates. This is why snapshots are
    rows and why nothing ever updates them.
    """
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])

    run = _run(client, sr_finance_headers, "wip_deferred_revenue")
    filed = next(
        s
        for s in client.get(
            f"/study_radar/reports/runs/{run['id']}/snapshots",
            headers=sr_finance_headers,
        ).json()
        if s["study_id"] == study["id"]
    )
    recognised_then = Decimal(filed["revenue_recognized"])

    # Move the study on: more work complete, and a bigger value.
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_finance_headers,
        json={"financials": {"base_study_value": "250000.00"}},
    )
    live = client.get(
        f"/study_radar/studies/{study['id']}/revenue?as_of={AS_OF.isoformat()}",
        headers=sr_finance_headers,
    ).json()
    assert Decimal(live["revenue_recognized"]) != recognised_then

    after = next(
        s
        for s in client.get(
            f"/study_radar/reports/runs/{run['id']}/snapshots",
            headers=sr_finance_headers,
        ).json()
        if s["study_id"] == study["id"]
    )
    assert Decimal(after["revenue_recognized"]) == recognised_then
    assert after["frozen_at"] == filed["frozen_at"]


def test_a_snapshot_carries_the_identity_it_had_at_the_time(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Denormalised on purpose: a filed figure has to still read correctly once
    the study has been renamed."""
    study = _study(
        client, sr_finance_headers, sponsor_partner, db, title="Original title"
    )
    _with_milestones(client, sr_finance_headers, study["id"])
    run = _run(client, sr_finance_headers, "wip_deferred_revenue")

    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_finance_headers,
        json={"title": "Renamed after the report"},
    )

    filed = next(
        s
        for s in client.get(
            f"/study_radar/reports/runs/{run['id']}/snapshots",
            headers=sr_finance_headers,
        ).json()
        if s["study_id"] == study["id"]
    )
    assert filed["study_title"] == "Original title"


def test_there_is_no_way_to_write_a_snapshot(client, seeded_config):
    """Spec 9.2: written once by the run that produced it, never updated.

    Asserted against the routing table rather than by trying a PUT, because the
    guarantee is that no such endpoint exists at all -- a 405 on one URL would
    say nothing about the next one somebody adds.
    """
    spec = {"paths": route_paths(client.app)}
    snapshot_paths = [
        path
        for path in spec["paths"]
        if "snapshot" in path and path.startswith("/study_radar")
    ]
    assert snapshot_paths, "the read endpoint should exist"
    for path in snapshot_paths:
        methods = set(spec["paths"][path]) - {"parameters"}
        assert methods == {"get"}, f"{path} exposes {methods}"


def test_deleting_a_run_takes_its_snapshots_with_it(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    from api.v1.study_radar.models import RecognitionSnapshot

    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])
    run = _run(client, sr_finance_headers, "wip_deferred_revenue")

    import uuid as uuid_module

    run_uuid = uuid_module.UUID(run["id"])
    assert (
        db.query(RecognitionSnapshot)
        .filter(RecognitionSnapshot.report_run_id == run_uuid)
        .count()
        > 0
    )

    deleted = client.delete(
        f"/study_radar/reports/runs/{run['id']}", headers=sr_finance_headers
    )
    assert deleted.status_code == 204, deleted.text

    db.expire_all()
    assert (
        db.query(RecognitionSnapshot)
        .filter(RecognitionSnapshot.report_run_id == run_uuid)
        .count()
        == 0
    )


# ── The delta report ──────────────────────────────────────────────────────────


def test_the_delta_report_reads_filed_runs_rather_than_recomputing(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """A prior run's figures are what that run said. Recomputing them against
    today's dates would answer a question nobody asked."""
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])

    first = _run(client, sr_finance_headers, "wip_deferred_revenue")
    assert first["status"] == "succeeded"

    second = _run(client, sr_finance_headers, "wip_deferred_revenue")
    assert second["previous_run_id"] == first["id"]

    delta = _run(
        client,
        sr_finance_headers,
        "not_on_prior_run",
        current_run_id=second["id"],
        prior_run_id=first["id"],
    )
    assert delta["status"] == "succeeded", delta.get("error_message")
    assert delta["has_artifact"] is True


def test_a_delta_with_nothing_filed_says_so_rather_than_failing(
    client, seeded_config, sr_admin_headers
):
    """Nothing to compare is an answer, not an error: the run succeeds and its
    workbook says why it is empty.

    Named rather than left to "the latest run". The tenant is shared and its
    rows persist across a worker's tests, so whether anything is filed by the
    time this runs depends on scheduling — the delta test above and the
    nightly snapshot both file runs. This used to assert ``row_count == 0``,
    which only held when an earlier test had happened to file two identical
    runs; the genuine nothing-filed path returns its one-line message instead.
    A run id that was never filed reaches that path on every worker, in every
    order.
    """
    import io
    import uuid

    from openpyxl import load_workbook

    run = _run(
        client, sr_admin_headers, "not_on_prior_run", current_run_id=str(uuid.uuid4())
    )
    assert run["status"] == "succeeded", run.get("error_message")

    workbook = load_workbook(io.BytesIO(_artifact(client, sr_admin_headers, run["id"])))
    assert workbook.sheetnames == ["Nothing to compare"]
    message = workbook["Nothing to compare"].cell(row=2, column=1).value
    assert "has been filed yet" in message


# ── The other reports ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "report_type,extra",
    [
        ("master_study_schedule", {}),
        ("master_study_schedule", {"archived_only": True}),
        ("predicted_quotation_sent", {}),
        (
            "predicted_revenue",
            {"window_start": "2026-01-01", "window_end": "2026-12-31"},
        ),
    ],
)
def test_every_report_runs_and_stores_something(
    client,
    db,
    seeded_config,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
    report_type,
    extra,
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])

    run = _run(client, sr_finance_headers, report_type, **extra)
    assert run["status"] == "succeeded", run.get("error_message")
    assert _artifact(client, sr_finance_headers, run["id"])[:2] == b"PK"


def test_the_study_financial_report_covers_one_study(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])
    client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_finance_headers,
        json={},
    )

    run = _run(client, sr_finance_headers, "study_financial", study_id=study["id"])
    assert run["status"] == "succeeded", run.get("error_message")
    assert run["row_count"] > 0


def test_the_archived_variant_is_a_flag_not_a_report_type(
    client, seeded_config, sr_admin_headers
):
    """Two report types would be two places to fix a column. The spec asks for
    the variant; it is the same query with a different filter."""
    run = _run(client, sr_admin_headers, "master_study_schedule", archived_only=True)
    assert run["status"] == "succeeded", run.get("error_message")
    assert run["params"]["archived_only"] is True


# ── Permissions ───────────────────────────────────────────────────────────────


def test_running_reports_needs_run_reports(
    client, seeded_config, sr_technician_headers
):
    response = client.post(
        "/study_radar/reports/runs",
        headers=sr_technician_headers,
        json={
            "report_type": "wip_deferred_revenue",
            "params": {"as_of_date": AS_OF.isoformat()},
        },
    )
    assert response.status_code == 403


def test_downloading_an_artifact_needs_run_reports(
    client,
    db,
    seeded_config,
    sr_technician_headers,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
):
    """A filed report is a financial document, not a public file."""
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])
    run = _run(client, sr_finance_headers, "wip_deferred_revenue")

    response = client.get(
        f"/study_radar/reports/runs/{run['id']}/download",
        headers=sr_technician_headers,
    )
    assert response.status_code == 403


def test_snapshots_are_behind_view_financials(
    client,
    db,
    seeded_config,
    sr_schedule_reviewer_headers,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
):
    """A Master Schedule Reviewer may run reports without seeing the money."""
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])
    run = _run(client, sr_finance_headers, "wip_deferred_revenue")

    assert (
        client.get(
            "/study_radar/reports/runs", headers=sr_schedule_reviewer_headers
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/study_radar/reports/runs/{run['id']}/snapshots",
            headers=sr_schedule_reviewer_headers,
        ).status_code
        == 403
    )


def test_deleting_a_run_needs_manage_report_runs(
    client,
    db,
    seeded_config,
    sr_schedule_reviewer_headers,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _with_milestones(client, sr_finance_headers, study["id"])
    run = _run(client, sr_finance_headers, "wip_deferred_revenue")

    response = client.delete(
        f"/study_radar/reports/runs/{run['id']}",
        headers=sr_schedule_reviewer_headers,
    )
    assert response.status_code == 403


# ── Saved views (spec 6) ──────────────────────────────────────────────────────


def test_a_reader_can_keep_their_own_filters(client, seeded_config, sr_guest_headers):
    """Guarded by `read`: a saved view is a personal convenience over data the
    caller can already see."""
    created = client.post(
        "/study_radar/saved-views",
        headers=sr_guest_headers,
        json={
            "screen_key": "studies",
            "name": "My GLP studies",
            "params": {"is_glp": True},
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["params"] == {"is_glp": True}

    listed = client.get(
        "/study_radar/saved-views?screen_key=studies", headers=sr_guest_headers
    ).json()
    assert created.json()["id"] in {v["id"] for v in listed}


def test_one_persons_views_are_not_anothers(
    client, seeded_config, sr_guest_headers, sr_admin_headers
):
    mine = client.post(
        "/study_radar/saved-views",
        headers=sr_guest_headers,
        json={"screen_key": "studies", "name": "Private", "params": {}},
    ).json()

    listed = client.get("/study_radar/saved-views", headers=sr_admin_headers).json()
    assert mine["id"] not in {v["id"] for v in listed}


def test_a_shared_view_is_visible_but_stays_its_authors_to_edit(
    client, seeded_config, sr_guest_headers, sr_admin_headers
):
    """Otherwise one person's tidy-up silently rewrites everybody's filters."""
    shared = client.post(
        "/study_radar/saved-views",
        headers=sr_guest_headers,
        json={
            "screen_key": "studies",
            "name": "Team view",
            "params": {},
            "is_shared": True,
        },
    ).json()

    listed = client.get("/study_radar/saved-views", headers=sr_admin_headers).json()
    assert shared["id"] in {v["id"] for v in listed}

    response = client.patch(
        f"/study_radar/saved-views/{shared['id']}",
        headers=sr_admin_headers,
        json={"name": "Renamed by someone else"},
    )
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "saved_view.not_yours"
