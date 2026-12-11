"""The state machine over HTTP (spec 5.1).

The transition table itself is tested exhaustively and without a database in
``domain/test_state_machine.py``. What is tested here is the wiring: that the
manual `/state` endpoint is the only way a *person* moves a study, that its
preconditions read real data, that regulated moves demand a reason and a
signature, and that side effects run. The other mover, milestone completion,
is covered further down — it takes `state` wherever `status_id` derives to,
deliberately bypassing this same table.
"""

import uuid
from decimal import Decimal


def _create(client, headers, **overrides):
    payload = {"title": "Lifecycle study", **overrides}
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _move(client, headers, study_id, target, **body):
    return client.patch(
        f"/study_radar/studies/{study_id}/state",
        headers=headers,
        json={"target": target, **body},
    )


def _numbering_parts(client, headers):
    def pick(domain, code):
        rows = client.get(
            f"/study_radar/reference-values?domain={domain}", headers=headers
        ).json()
        return next(r for r in rows if r["code"] == code)["id"]

    return {
        "study_code_id": pick("study_code", "glp"),
        "site_id": pick("site", "kansas"),
        "species_id": pick("species", "rat"),
    }


def _status_id(client, headers, code):
    rows = client.get("/study_radar/statuses", headers=headers).json()
    return next(r for r in rows if r["code"] == code)["id"]


def _milestones_with_status(milestones, status_id):
    return [m for m in milestones if m["status_id"] == status_id]


def _complete_all(client, headers, study_id, milestones):
    for m in milestones:
        response = _complete_milestone(client, headers, study_id, m["id"])
        assert response.status_code == 200, response.text


def _walk_to_protocol_issued(client, headers, sale_order_id):
    """A study whose `state` has reached `protocol_issued` purely by
    completing its `uninitiated` milestones — with no `/state` call, no
    signature, and no study director ever assigned. Matches Odoo's
    `mark_complete`, which sets ``self.study_id.state =
    self.status_id.state_association`` directly; see
    ``services/milestones.py::_sync_state_to_status``."""
    study = _create(
        client,
        headers,
        sale_order_id=sale_order_id,
        design=_numbering_parts(client, headers),
        schedule={"date_costing_provided": "2026-02-01"},
    )
    _move(client, headers, study["id"], "negotiation")
    _move(client, headers, study["id"], "blue_sky")
    _move(client, headers, study["id"], "won")

    # `generate_default_milestones` (the `won` side effect) is best-effort and
    # silently no-ops without a study type to match a default template to —
    # this study has none, so the milestones are generated explicitly here,
    # the same way a coordinator would from the study page.
    templates = client.get("/study_radar/milestone-templates", headers=headers).json()
    standard = next(t for t in templates if t["code"] == "standard")
    generated = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=headers,
        json={"template_id": standard["id"]},
    )
    assert generated.status_code == 200, generated.text

    milestones = client.get(
        f"/study_radar/studies/{study['id']}/milestones", headers=headers
    ).json()
    uninitiated_status = _status_id(client, headers, "uninitiated")
    _complete_all(
        client,
        headers,
        study["id"],
        _milestones_with_status(milestones, uninitiated_status),
    )

    moved = client.get(f"/study_radar/studies/{study['id']}", headers=headers).json()
    assert moved["state"] == "protocol_issued", (
        "completing every 'uninitiated' milestone should carry the study "
        "straight past the signed 'won'→'uninitiated' hop, exactly as "
        "Odoo's mark_complete does"
    )
    assert moved["study_director_id"] is None, (
        "the signed hop this skipped is the one that assigns a director — "
        "nothing here should have done that instead"
    )

    protocol_issued_status = _status_id(client, headers, "protocol_issued")
    protocol_milestones = _milestones_with_status(milestones, protocol_issued_status)
    assert len(protocol_milestones) == 2, (
        "the seeded 'protocol_issued' status carries two activities — "
        "client_signs_protocol and study_director_signs_protocol"
    )

    return study["id"], protocol_milestones


# ── Milestone-driven auto-advance ────────────────────────────────────────────
#
# `services/milestones.py::_sync_state_to_status`, called from
# `recompute_status` whenever a milestone's completion changes. It sets
# `state` from `status_id.state_association` directly — no precondition, no
# permission, no signature, no reason — matching Odoo's own
# `mark_started`/`mark_complete` (`study_milestone.py:259-311`) rather than
# the manual `/state` endpoint's gated transition table.


def _complete_milestone(client, headers, study_id, milestone_id):
    return client.post(
        f"/study_radar/studies/{study_id}/milestones/{milestone_id}/complete",
        headers=headers,
        json={},
    )


def test_completing_the_last_protocol_milestone_auto_advances_the_study(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """No `/state` call at all — completing the milestone is what moves it."""
    headers = sr_admin_headers
    study_id, protocol_milestones = _walk_to_protocol_issued(
        client, headers, sale_order_id
    )

    first, second = protocol_milestones
    completed_first = _complete_milestone(client, headers, study_id, first["id"])
    assert completed_first.status_code == 200, completed_first.text
    still_here = client.get(f"/study_radar/studies/{study_id}", headers=headers).json()
    assert still_here["state"] == "protocol_issued", (
        "only one of the two protocol_issued milestones is complete"
    )

    completed_second = _complete_milestone(client, headers, study_id, second["id"])
    assert completed_second.status_code == 200, completed_second.text
    moved = client.get(f"/study_radar/studies/{study_id}", headers=headers).json()
    assert moved["state"] == "experimental", (
        "all protocol_issued milestones are complete now, so status — and "
        "therefore state — has moved on"
    )


def test_auto_advance_stops_where_the_facts_stop_not_where_a_gate_would(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """Completing every protocol_issued milestone must not also silently
    complete `experimental` — its own milestones are untouched, so that is
    where derivation actually stops, gate or no gate. The manual `/state`
    endpoint still refuses to be pushed past that on its own table."""
    headers = sr_admin_headers
    study_id, protocol_milestones = _walk_to_protocol_issued(
        client, headers, sale_order_id
    )
    _complete_all(client, headers, study_id, protocol_milestones)

    moved = client.get(f"/study_radar/studies/{study_id}", headers=headers).json()
    assert moved["state"] == "experimental"

    ahead = _move(client, headers, study_id, "report_typing")
    assert ahead.status_code == 409, ahead.text
    assert ahead.json()["code"] == "transition.precondition_failed"


def test_milestone_completion_crosses_every_signed_hop_but_the_archival_one(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """The full ladder, driven by nothing but milestone completions: state
    should sail past `won`→`uninitiated`, `uninitiated`→`protocol_issued` and
    `draft_report_delivered`→`final_report_delivered` — all three
    signature-gated in the manual table — with zero signatures ever recorded.

    The one hop that does NOT happen automatically is into `completed`
    ('Archived'): unlike the others, that transition's precondition checks
    the invoice schedule — real financial data a milestone completion has no
    bearing on, not merely a signature — so it stays a deliberate, reasoned
    act."""
    headers = sr_admin_headers
    study_id, protocol_milestones = _walk_to_protocol_issued(
        client, headers, sale_order_id
    )
    _complete_all(client, headers, study_id, protocol_milestones)

    milestones = client.get(
        f"/study_radar/studies/{study_id}/milestones", headers=headers
    ).json()
    for code in (
        "experimental",
        "report_typing",
        "unaudited_draft_report_delivered",
        "draft_report_delivered",
    ):
        status_id = _status_id(client, headers, code)
        _complete_all(
            client, headers, study_id, _milestones_with_status(milestones, status_id)
        )

    moved = client.get(f"/study_radar/studies/{study_id}", headers=headers).json()
    assert moved["state"] == "final_report_delivered", (
        "completing every draft_report_delivered milestone should carry the "
        "study straight past the signed draft_report_delivered→"
        "final_report_delivered hop"
    )

    signatures = client.get(
        f"/study_radar/studies/{study_id}/signatures", headers=headers
    ).json()
    assert signatures == [], "no signed act happened anywhere along this walk"

    # The last activity ('Archive Study') completes the final_report_delivered
    # status entirely, which derives the study onward to 'archived' -- but
    # that must not carry `state` into 'completed' on its own.
    final_status = _status_id(client, headers, "final_report_delivered")
    _complete_all(
        client, headers, study_id, _milestones_with_status(milestones, final_status)
    )
    still_final = client.get(f"/study_radar/studies/{study_id}", headers=headers).json()
    assert still_final["state"] == "final_report_delivered", (
        "archiving stays a reasoned act, gated on the invoice schedule — a "
        "milestone completion must not stand in for it"
    )


# ── Rejection by default ──────────────────────────────────────────────────────


def test_a_transition_not_in_the_table_is_refused(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = _move(client, sr_admin_headers, study["id"], "experimental", reason="x")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "transition.not_allowed"


def test_a_refused_transition_leaves_the_study_alone(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "experimental", reason="x")
    after = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
    ).json()
    assert after["state"] == "new"
    assert after["version"] == study["version"]


def test_a_study_cannot_transition_to_its_own_state(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = _move(client, sr_admin_headers, study["id"], "new")
    assert response.status_code == 409


# ── Preconditions read real data ──────────────────────────────────────────────


def test_negotiation_requires_a_linked_quotation(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = _move(client, sr_admin_headers, study["id"], "negotiation")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "transition.precondition_failed"
    assert "quotation" in response.json()["message"]


def test_won_requires_the_parts_a_study_number_is_built_from(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    assert (
        _move(client, sr_admin_headers, study["id"], "negotiation").status_code == 200
    )
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"schedule": {"date_costing_provided": "2026-02-01"}},
    )
    assert _move(client, sr_admin_headers, study["id"], "blue_sky").status_code == 200

    response = _move(client, sr_admin_headers, study["id"], "won")
    assert response.status_code == 409
    assert "study code, species and site" in response.json()["message"]


# ── Side effects ──────────────────────────────────────────────────────────────


def test_reaching_negotiation_stamps_the_scheduling_request(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    moved = _move(client, sr_admin_headers, study["id"], "negotiation").json()
    assert moved["schedule"]["date_scheduling_requested"] is not None


def test_reaching_won_generates_the_study_number(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """The transition table names `generate_study_number` as a side effect, so
    a won study is a numbered study without anyone having to remember."""
    study = _create(
        client,
        sr_admin_headers,
        sale_order_id=sale_order_id,
        design=_numbering_parts(client, sr_admin_headers),
        schedule={"date_costing_provided": "2026-02-01"},
    )
    _move(client, sr_admin_headers, study["id"], "negotiation")
    _move(client, sr_admin_headers, study["id"], "blue_sky")
    won = _move(client, sr_admin_headers, study["id"], "won").json()

    assert won["state"] == "won"
    assert won["study_number"], "reaching Won should assign a number"
    # SCYY-NNNS: GLP (2), Kansas (1), the year, then counter and species (1).
    assert won["study_number"].startswith("21")
    assert won["study_number"].endswith("1")


# ── Regulated transitions ─────────────────────────────────────────────────────


def test_cancelling_requires_a_reason(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    response = _move(client, sr_admin_headers, study["id"], "cancelled")
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "transition.reason_required"


def test_cancelling_records_the_reason_on_the_study(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    cancelled = _move(
        client,
        sr_admin_headers,
        study["id"],
        "cancelled",
        reason="Sponsor withdrew funding.",
    ).json()
    assert cancelled["state"] == "cancelled"
    assert cancelled["cancelled_reason"] == "Sponsor withdrew funding."


def test_a_cancelled_study_has_nowhere_left_to_go(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "cancelled", reason="Withdrawn.")
    options = client.get(
        f"/study_radar/studies/{study['id']}/transitions", headers=sr_admin_headers
    ).json()
    assert options == []


def test_a_study_can_be_archived_from_any_non_terminal_state(
    client, seeded_config, sr_admin_headers
):
    """Archiving does not wait for the end of the ladder -- a brand-new study,
    with nothing yet invoiced, can be shelved immediately. See
    domain/test_state_machine.py::test_archivable_from_every_non_terminal_state."""
    study = _create(client, sr_admin_headers)
    assert study["state"] == "new"
    archived = _move(
        client, sr_admin_headers, study["id"], "completed", reason="No longer needed."
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["state"] == "completed"


def test_a_signed_transition_without_a_password_is_refused(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """Moving to uninitiated is the Study Director accepting appointment --
    a signed act under 21 CFR Part 11, not a state change."""
    study = _create(
        client,
        sr_admin_headers,
        sale_order_id=sale_order_id,
        design=_numbering_parts(client, sr_admin_headers),
        schedule={"date_costing_provided": "2026-02-01"},
    )
    _move(client, sr_admin_headers, study["id"], "negotiation")
    _move(client, sr_admin_headers, study["id"], "blue_sky")
    _move(client, sr_admin_headers, study["id"], "won")

    me = client.get("/users/me", headers=sr_admin_headers).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={
            "study_director_id": me["id"],
            "reason": "Director appointed at award.",
        },
    )

    response = _move(
        client,
        sr_admin_headers,
        study["id"],
        "uninitiated",
        reason="Award confirmed.",
    )
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "transition.signature_required"


def test_a_signed_transition_with_a_wrong_password_is_refused(
    client, seeded_config, sr_admin_identity, sale_order_id
):
    headers = sr_admin_identity["headers"]
    study = _create(
        client,
        headers,
        sale_order_id=sale_order_id,
        design=_numbering_parts(client, headers),
        schedule={"date_costing_provided": "2026-02-01"},
    )
    _move(client, headers, study["id"], "negotiation")
    _move(client, headers, study["id"], "blue_sky")
    _move(client, headers, study["id"], "won")

    me = client.get("/users/me", headers=headers).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"study_director_id": me["id"], "reason": "Director appointed."},
    )

    response = _move(
        client,
        headers,
        study["id"],
        "uninitiated",
        reason="Award confirmed.",
        password="NotTheRightPassword!",
    )
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "signature.reauthentication_failed"

    still_won = client.get(
        f"/study_radar/studies/{study['id']}", headers=headers
    ).json()
    assert still_won["state"] == "won", "a failed signature must not move the study"


def test_a_signed_transition_succeeds_and_records_the_signature(
    client, seeded_config, sr_admin_identity, sale_order_id
):
    headers = sr_admin_identity["headers"]
    password = sr_admin_identity["creds"]["password"]
    study = _create(
        client,
        headers,
        sale_order_id=sale_order_id,
        design=_numbering_parts(client, headers),
        schedule={"date_costing_provided": "2026-02-01"},
    )
    _move(client, headers, study["id"], "negotiation")
    _move(client, headers, study["id"], "blue_sky")
    _move(client, headers, study["id"], "won")

    me = client.get("/users/me", headers=headers).json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"study_director_id": me["id"], "reason": "Director appointed."},
    )

    moved = _move(
        client,
        headers,
        study["id"],
        "uninitiated",
        reason="Award confirmed and director accepted.",
        password=password,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["state"] == "uninitiated"

    signatures = client.get(
        f"/study_radar/studies/{study['id']}/signatures", headers=headers
    ).json()
    assert [s["meaning"] for s in signatures] == ["study_director_assignment"]
    assert signatures[0]["is_still_valid"] is True
    assert "Study Director" in signatures[0]["signed_meaning"]


# ── Permissions ───────────────────────────────────────────────────────────────


def test_a_transition_requires_the_verb_the_table_names(
    client, seeded_config, sr_admin_headers, sr_technician_headers, sale_order_id
):
    """`manage_pipeline` is what moves a study through the sales stages, and a
    bench technician does not hold it."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    response = _move(client, sr_technician_headers, study["id"], "negotiation")
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "transition.forbidden"


def test_the_transitions_endpoint_explains_what_is_blocking_each_move(
    client, seeded_config, sr_admin_headers
):
    """An action that silently disappears is harder to work with than one that
    says why it cannot run."""
    study = _create(client, sr_admin_headers)
    options = client.get(
        f"/study_radar/studies/{study['id']}/transitions", headers=sr_admin_headers
    ).json()
    by_target = {o["target"]: o for o in options}

    assert by_target["negotiation"]["allowed"] is False
    assert "quotation" in by_target["negotiation"]["reason"]
    # Cancellation has no precondition, so a study can always be cleaned up.
    assert by_target["cancelled"]["allowed"] is True
    assert by_target["cancelled"]["requires_reason"] is True


def test_the_transitions_endpoint_reflects_the_callers_own_verbs(
    client, seeded_config, sr_admin_headers, sr_technician_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    as_technician = {
        o["target"]: o
        for o in client.get(
            f"/study_radar/studies/{study['id']}/transitions",
            headers=sr_technician_headers,
        ).json()
    }
    assert as_technician["negotiation"]["allowed"] is False
    assert "permission" in as_technician["negotiation"]["reason"]


def test_a_stale_version_blocks_a_transition_too(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "Moved on"},
    )
    response = _move(
        client,
        sr_admin_headers,
        study["id"],
        "negotiation",
        expected_version=study["version"],
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "study.version_conflict"


def test_a_transition_on_a_missing_study_is_not_found(
    client, seeded_config, sr_admin_headers
):
    response = _move(client, sr_admin_headers, str(uuid.uuid4()), "negotiation")
    assert response.status_code == 404


# ── Archiving is no longer gated on open invoice-schedule lines ────────────────


def test_archiving_is_no_longer_blocked_by_open_invoice_schedule_lines(
    client, db, seeded_config, sr_admin_headers
):
    """The precondition that used to refuse archiving over unbilled containers
    is gone -- a study can be shelved at any status regardless of what's still
    unbilled, the same unconditional way cancelling always could."""
    from api.v1.study_radar.models import Study, StudyInvoiceSchedule

    study = _create(client, sr_admin_headers)
    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    db.add(
        StudyInvoiceSchedule(
            company_id=row.company_id,
            study_id=row.id,
            name="Container 1",
            percentage=Decimal("100"),
            amount_to_invoice=Decimal("1000.00"),
            needs_invoicing=True,
        )
    )
    db.commit()

    archived = _move(
        client, sr_admin_headers, study["id"], "completed", reason="Shelved anyway."
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["state"] == "completed"


# ── Uncancel / Unarchive ─────────────────────────────────────────────────────


def _uncancel(client, headers, study_id, **body):
    return client.post(
        f"/study_radar/studies/{study_id}/uncancel", headers=headers, json=body
    )


def _unarchive(client, headers, study_id, **body):
    return client.post(
        f"/study_radar/studies/{study_id}/unarchive", headers=headers, json=body
    )


def test_uncancel_restores_the_state_the_study_was_cancelled_from(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    moved = _move(client, sr_admin_headers, study["id"], "negotiation")
    assert moved.status_code == 200, moved.text
    cancelled = _move(
        client, sr_admin_headers, study["id"], "cancelled", reason="Paused."
    )
    assert cancelled.json()["state"] == "cancelled"

    response = _uncancel(
        client, sr_admin_headers, study["id"], reason="Client came back."
    )
    assert response.status_code == 200, response.text
    restored = response.json()
    assert restored["state"] == "negotiation"
    assert restored["cancelled_reason"] is None


def test_an_uncancelled_study_can_use_the_normal_ladder_again(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "cancelled", reason="x")
    _uncancel(client, sr_admin_headers, study["id"], reason="back on")

    options = client.get(
        f"/study_radar/studies/{study['id']}/transitions", headers=sr_admin_headers
    ).json()
    assert "negotiation" in {o["target"] for o in options}


def test_uncancel_requires_a_reason(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "cancelled", reason="x")
    response = _uncancel(client, sr_admin_headers, study["id"], reason="")
    assert response.status_code == 422


def test_uncancel_requires_the_manage_operations_verb(
    client, seeded_config, sr_admin_headers, sr_archivist_headers
):
    """The Archivist role can archive/unarchive but was never granted
    ``manage_operations`` -- the verb cancelling itself needs."""
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "cancelled", reason="x")
    response = _uncancel(
        client, sr_archivist_headers, study["id"], reason="Trying anyway."
    )
    assert response.status_code == 403


def test_uncancelling_a_study_that_isnt_cancelled_is_refused(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = _uncancel(client, sr_admin_headers, study["id"], reason="x")
    assert response.status_code == 409
    assert response.json()["code"] == "study.not_cancelled"


def test_uncancel_falls_back_to_new_if_the_prior_state_was_never_recorded(
    client, db, seeded_config, sr_admin_headers
):
    """Guards data cancelled before ``state_before_terminal`` existed."""
    from api.v1.study_radar.models import Study

    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "negotiation")
    _move(client, sr_admin_headers, study["id"], "cancelled", reason="x")

    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    row.state_before_terminal = None
    db.commit()

    response = _uncancel(
        client, sr_admin_headers, study["id"], reason="recovering old data"
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "new"


def test_uncancel_is_blocked_by_a_stale_version(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    cancelled = _move(
        client, sr_admin_headers, study["id"], "cancelled", reason="x"
    ).json()
    response = _uncancel(
        client,
        sr_admin_headers,
        study["id"],
        reason="back on",
        expected_version=cancelled["version"] - 1,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "study.version_conflict"


def test_unarchive_restores_the_state_the_study_was_archived_from(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    moved = _move(client, sr_admin_headers, study["id"], "negotiation")
    assert moved.status_code == 200, moved.text
    archived = _move(
        client, sr_admin_headers, study["id"], "completed", reason="Shelved."
    )
    assert archived.json()["state"] == "completed"

    response = _unarchive(
        client, sr_admin_headers, study["id"], reason="Reopened for more work."
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "negotiation"


def test_unarchive_requires_a_reason(client, seeded_config, sr_admin_headers):
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "completed", reason="x")
    response = _unarchive(client, sr_admin_headers, study["id"], reason="")
    assert response.status_code == 422


def test_unarchive_requires_the_archive_study_verb(
    client, seeded_config, sr_admin_headers, sr_coordinator_headers
):
    """The Study Coordinator role can cancel/uncancel but was never granted
    ``archive_study`` -- the verb archiving itself needs."""
    study = _create(client, sr_admin_headers)
    _move(client, sr_admin_headers, study["id"], "completed", reason="x")
    response = _unarchive(
        client, sr_coordinator_headers, study["id"], reason="Trying anyway."
    )
    assert response.status_code == 403


def test_unarchiving_a_study_that_isnt_archived_is_refused(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = _unarchive(client, sr_admin_headers, study["id"], reason="x")
    assert response.status_code == 409
    assert response.json()["code"] == "study.not_archived"
