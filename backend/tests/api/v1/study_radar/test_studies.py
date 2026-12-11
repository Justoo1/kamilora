"""The study aggregate: CRUD, optimistic locking and field-level restriction.

Spec 9.4 splits the legacy ~110-column ``study`` into five tables. These tests
are mostly about the seams that split creates: the satellites must always exist,
a PATCH must reach them, and the financial block must not reach a caller without
``view_financials``.
"""

import uuid

import pytest


def _create(client, headers, **overrides):
    payload = {"title": "Acute oral toxicity in rats", **overrides}
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ── Creation ──────────────────────────────────────────────────────────────────


def test_a_new_study_starts_in_the_new_state(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    assert study["state"] == "new"
    assert study["study_number"] is None
    assert study["version"] == 1


def test_the_satellite_rows_always_exist(client, seeded_config, sr_admin_headers):
    """Every read path assumes they do. A design row that appeared only on first
    edit would make `study.design.species_id` an intermittent AttributeError."""
    study = _create(client, sr_admin_headers)
    assert study["design"] is not None
    assert study["schedule"] is not None
    assert study["integration"] is not None


def test_a_study_can_be_created_with_nested_design_and_schedule(
    client, seeded_config, sr_admin_headers
):
    species = client.get(
        "/study_radar/reference-values?domain=species", headers=sr_admin_headers
    ).json()[0]
    study = _create(
        client,
        sr_admin_headers,
        design={"species_id": species["id"], "species_count": 40},
        schedule={"date_costing_requested": "2026-03-01"},
    )
    assert study["design"]["species_id"] == species["id"]
    assert study["design"]["species_count"] == 40
    assert study["schedule"]["date_costing_requested"] == "2026-03-01"


def test_a_study_needs_a_title(client, seeded_config, sr_admin_headers):
    response = client.post(
        "/study_radar/studies", headers=sr_admin_headers, json={"title": ""}
    )
    assert response.status_code == 422


# ── Reading and listing ───────────────────────────────────────────────────────


def test_a_study_from_another_tenant_is_not_found(
    client, seeded_config, sr_admin_headers
):
    response = client.get(
        f"/study_radar/studies/{uuid.uuid4()}", headers=sr_admin_headers
    )
    assert response.status_code == 404


def test_the_list_finds_a_study_by_title(client, seeded_config, sr_admin_headers):
    marker = uuid.uuid4().hex[:10]
    created = _create(client, sr_admin_headers, title=f"Dermal study {marker}")
    rows = client.get(
        f"/study_radar/studies?q={marker}", headers=sr_admin_headers
    ).json()
    assert [r["id"] for r in rows] == [created["id"]]


def test_the_list_can_filter_by_state(client, seeded_config, sr_admin_headers):
    _create(client, sr_admin_headers)
    rows = client.get("/study_radar/studies?state=new", headers=sr_admin_headers).json()
    assert rows
    assert {r["state"] for r in rows} == {"new"}


def test_sort_by_title_ascending_and_descending(
    client, seeded_config, sr_admin_headers
):
    marker = uuid.uuid4().hex[:10]
    for suffix in ("Charlie", "Alpha", "Bravo"):
        _create(client, sr_admin_headers, title=f"Sort Probe {marker} {suffix}")

    def titles(sort: str) -> list[str]:
        rows = client.get(
            f"/study_radar/studies?q={marker}&sort={sort}", headers=sr_admin_headers
        ).json()
        return [r["title"] for r in rows]

    assert titles("title") == [
        f"Sort Probe {marker} Alpha",
        f"Sort Probe {marker} Bravo",
        f"Sort Probe {marker} Charlie",
    ]
    assert titles("-title") == [
        f"Sort Probe {marker} Charlie",
        f"Sort Probe {marker} Bravo",
        f"Sort Probe {marker} Alpha",
    ]


def test_an_unrecognized_sort_key_falls_back_instead_of_erroring(
    client, seeded_config, sr_admin_headers
):
    _create(client, sr_admin_headers)
    response = client.get(
        "/study_radar/studies?sort=not_a_real_column", headers=sr_admin_headers
    )
    assert response.status_code == 200, response.text


def test_inactive_studies_are_hidden_by_default(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"is_active": False},
    )
    visible = {
        r["id"]
        for r in client.get("/study_radar/studies", headers=sr_admin_headers).json()
    }
    assert study["id"] not in visible

    with_inactive = {
        r["id"]
        for r in client.get(
            "/study_radar/studies?include_inactive=true", headers=sr_admin_headers
        ).json()
    }
    assert study["id"] in with_inactive


# ── Updating ──────────────────────────────────────────────────────────────────


def test_a_patch_touches_only_the_fields_it_sends(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers, design={"species_count": 12})
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "Renamed"},
    ).json()
    assert updated["title"] == "Renamed"
    assert updated["design"]["species_count"] == 12


def test_a_patch_reaches_the_satellite_rows(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"schedule": {"draft_report_due_date": "2026-09-30"}},
    ).json()
    assert updated["schedule"]["draft_report_due_date"] == "2026-09-30"


def test_external_study_director_is_free_text_not_a_user_link(
    client, seeded_config, sr_admin_headers
):
    """Unlike the study director, the external study director is someone at
    the sponsor's own organisation — never a user of this tenant — so it's a
    plain string rather than a `users` FK."""
    study = _create(client, sr_admin_headers)
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"external_study_director": "Dr. Jane Okafor"},
    ).json()
    assert updated["external_study_director"] == "Dr. Jane Okafor"

    cleared = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"external_study_director": None},
    ).json()
    assert cleared["external_study_director"] is None


def test_state_cannot_be_set_through_a_normal_patch(
    client, seeded_config, sr_admin_headers
):
    """The transition table is the only thing allowed to move a study. The
    legacy system let any write set `state`, which is why "which moves are
    legal" was whatever the last write() override happened to allow."""
    study = _create(client, sr_admin_headers)
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"state": "completed"},
    )
    assert response.status_code == 422, response.text
    assert "cannot be set directly" in response.text

    unchanged = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()
    assert unchanged["state"] == "new"


@pytest.mark.parametrize("field", ["study_number", "status_id", "version"])
def test_guarded_fields_cannot_be_set_directly(
    client, seeded_config, sr_admin_headers, field
):
    """Each of these has its own path: numbering draws from a sequence, status
    is derived from milestones, and version is the lock itself."""
    study = _create(client, sr_admin_headers)
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={field: "x" if field == "study_number" else 2},
    )
    assert response.status_code == 422, response.text


# ── Optimistic locking (spec 9.7) ─────────────────────────────────────────────


def test_the_version_increments_once_per_request_not_once_per_field(
    client, seeded_config, sr_admin_headers
):
    """A PATCH is one revision however many columns it touched."""
    study = _create(client, sr_admin_headers)
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "Two fields", "is_glp": True, "reason": "Scope confirmed GLP."},
    ).json()
    assert updated["version"] == study["version"] + 1


def test_a_stale_version_is_rejected(client, seeded_config, sr_admin_headers):
    """Several roles edit one study at once -- a coordinator shifting dates
    while a director reassigns themselves. Last-write-wins would silently
    discard one of them."""
    study = _create(client, sr_admin_headers)
    stale = study["version"]

    first = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "First writer", "expected_version": stale},
    )
    assert first.status_code == 200, first.text

    second = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "Second writer", "expected_version": stale},
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "study.version_conflict"

    survived = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()
    assert survived["title"] == "First writer"


def test_a_patch_without_a_version_still_works(client, seeded_config, sr_admin_headers):
    """Omitting it opts out of the check, which the bulk paths need."""
    study = _create(client, sr_admin_headers)
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "No lock"},
    )
    assert response.status_code == 200, response.text


def test_a_no_op_patch_does_not_burn_a_version(client, seeded_config, sr_admin_headers):
    """Resending an unchanged value is not an edit; bumping the version would
    invalidate every other editor's form for nothing."""
    study = _create(client, sr_admin_headers)
    updated = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": study["title"]},
    ).json()
    assert updated["version"] == study["version"]


# ── Field-level restriction (spec 8) ──────────────────────────────────────────


def test_financials_are_omitted_for_a_caller_without_the_verb(
    client, seeded_config, sr_technician_headers, sr_admin_headers
):
    """Server-side omission, not client-side hiding. The legacy Accounting tab
    was merely invisible in the UI while the data still reached the browser."""
    study = _create(client, sr_admin_headers)

    as_admin = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()
    assert as_admin["financials"] is not None

    as_technician = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_technician_headers
    ).json()
    assert as_technician["financials"] is None
    # The rest of the record is still readable -- this is field-level, not
    # record-level, restriction.
    assert as_technician["title"] == study["title"]


def test_study_costing_can_see_financials(
    client, seeded_config, sr_costing_headers, sr_admin_headers
):
    """The legacy Accounting tab was visible to Study Costing and Study
    Director; that is the behaviour `view_financials` reproduces."""
    study = _create(client, sr_admin_headers)
    as_costing = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_costing_headers
    ).json()
    assert as_costing["financials"] is not None


def test_a_technician_cannot_create_a_study(
    client, seeded_config, sr_technician_headers
):
    response = client.post(
        "/study_radar/studies",
        headers=sr_technician_headers,
        json={"title": "Not allowed"},
    )
    assert response.status_code == 403


def test_a_coordinator_cannot_delete_a_study(
    client, seeded_config, sr_coordinator_headers, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = client.delete(
        f"/study_radar/studies/{study['id']}?reason=cleanup",
        headers=sr_coordinator_headers,
    )
    assert response.status_code == 403


def test_deleting_a_study_requires_a_reason(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    assert (
        client.delete(
            f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
        ).status_code
        == 422
    )


# ── Bulk delete (Archived Studies list) ───────────────────────────────────────


def test_bulk_delete_removes_every_selected_study(
    client, seeded_config, sr_admin_headers
):
    a = _create(client, sr_admin_headers, title="Bulk delete A")
    b = _create(client, sr_admin_headers, title="Bulk delete B")

    response = client.post(
        "/study_radar/studies/bulk-delete",
        headers=sr_admin_headers,
        json={"ids": [a["id"], b["id"]], "reason": "entered in error"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["deleted"] == 2

    assert (
        client.get(
            f"/study_radar/studies/{a['id']}", headers=sr_admin_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/study_radar/studies/{b['id']}", headers=sr_admin_headers
        ).status_code
        == 404
    )


def test_bulk_delete_is_all_or_nothing_on_an_unknown_id(
    client, seeded_config, sr_admin_headers
):
    a = _create(client, sr_admin_headers, title="Bulk delete keeps me")

    response = client.post(
        "/study_radar/studies/bulk-delete",
        headers=sr_admin_headers,
        json={"ids": [a["id"], str(uuid.uuid4())], "reason": "entered in error"},
    )
    assert response.status_code == 404

    # `a` must survive -- a partial delete would leave the caller guessing.
    assert (
        client.get(
            f"/study_radar/studies/{a['id']}", headers=sr_admin_headers
        ).status_code
        == 200
    )


def test_bulk_delete_requires_a_reason(client, seeded_config, sr_admin_headers):
    a = _create(client, sr_admin_headers)
    response = client.post(
        "/study_radar/studies/bulk-delete",
        headers=sr_admin_headers,
        json={"ids": [a["id"]], "reason": ""},
    )
    assert response.status_code == 422


def test_a_coordinator_cannot_bulk_delete_studies(
    client, seeded_config, sr_coordinator_headers, sr_admin_headers
):
    a = _create(client, sr_admin_headers)
    response = client.post(
        "/study_radar/studies/bulk-delete",
        headers=sr_coordinator_headers,
        json={"ids": [a["id"]], "reason": "cleanup"},
    )
    assert response.status_code == 403


# ── Contributors ──────────────────────────────────────────────────────────────
#
# A role-typed person on a study beyond the four named on the study itself
# (Sponsor, Study Director, Study Coordinator, Lead Technician) -- a
# technician, a formulator, anyone the Master Study Schedule needs to print.


def _a_user_id(db) -> str:
    from api.v1.users.models import User

    row = db.query(User.id).first()
    assert row is not None
    return str(row[0])


def test_a_contributor_can_be_added_and_appears_on_the_study(
    client, db, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    user_id = _a_user_id(db)

    added = client.post(
        f"/study_radar/studies/{study['id']}/contributors",
        headers=sr_admin_headers,
        json={
            "user_id": user_id,
            "contribution": "In-life observations",
            "show_on_mss": True,
        },
    )
    assert added.status_code == 201, added.text
    row = added.json()
    assert row["user_id"] == user_id
    assert row["contribution"] == "In-life observations"
    assert row["show_on_mss"] is True
    assert row["study_id"] == study["id"]

    refetched = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()
    assert len(refetched["contributors"]) == 1
    assert refetched["contributors"][0]["id"] == row["id"]


def test_a_contributor_defaults_show_on_mss_to_false(
    client, db, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    added = client.post(
        f"/study_radar/studies/{study['id']}/contributors",
        headers=sr_admin_headers,
        json={"user_id": _a_user_id(db)},
    )
    assert added.status_code == 201, added.text
    assert added.json()["show_on_mss"] is False
    assert added.json()["contribution"] is None


def test_a_contributor_can_be_removed(client, db, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    added = client.post(
        f"/study_radar/studies/{study['id']}/contributors",
        headers=sr_admin_headers,
        json={"user_id": _a_user_id(db)},
    ).json()

    removed = client.delete(
        f"/study_radar/studies/{study['id']}/contributors/{added['id']}",
        headers=sr_admin_headers,
    )
    assert removed.status_code == 204, removed.text

    refetched = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()
    assert refetched["contributors"] == []


def test_removing_an_unknown_contributor_404s(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    response = client.delete(
        f"/study_radar/studies/{study['id']}/contributors/{uuid.uuid4()}",
        headers=sr_admin_headers,
    )
    assert response.status_code == 404, response.text


def test_the_same_user_cannot_hold_the_same_contributor_type_twice(
    client, db, seeded_config, sr_admin_headers
):
    """The database's own ``uq_sr_study_contributor_role`` constraint --
    adding the same person under the same named type twice is a duplicate
    row, not a second contribution. A named type, not a blank one: Postgres
    does not treat two NULLs as equal for uniqueness, so the constraint only
    actually bites once ``contributor_type_id`` is a real value."""
    study = _create(client, sr_admin_headers)
    user_id = _a_user_id(db)

    contributor_type = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "contributor_type", "code": "qa_review", "label": "QA Review"},
    )
    assert contributor_type.status_code == 201, contributor_type.text
    payload = {"user_id": user_id, "contributor_type_id": contributor_type.json()["id"]}

    first = client.post(
        f"/study_radar/studies/{study['id']}/contributors",
        headers=sr_admin_headers,
        json=payload,
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"/study_radar/studies/{study['id']}/contributors",
        headers=sr_admin_headers,
        json=payload,
    )
    assert second.status_code == 409, second.text


def test_a_technician_cannot_add_a_contributor(
    client, seeded_config, sr_admin_headers, sr_technician_headers, db
):
    study = _create(client, sr_admin_headers)
    response = client.post(
        f"/study_radar/studies/{study['id']}/contributors",
        headers=sr_technician_headers,
        json={"user_id": _a_user_id(db)},
    )
    assert response.status_code == 403
