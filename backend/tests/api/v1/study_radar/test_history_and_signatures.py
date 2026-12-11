"""The study's history, and its electronic signatures (spec 9.1).

The history is a Chatter thread. The module used to keep its own append-only
``sr_audit_event`` table with a SHA-256 hash chain and an immutability trigger;
that is gone, and a study's history now lives where every other module's does --
``chatter_messages``, keyed by ``('sr_study', <study id>)`` -- read through the
platform's own endpoints and rendered by the platform's own widget.

Two mechanisms feed it, and these tests mostly do not care which one wrote a
given line, because a reader does not either:

* ``Study.__chatter_track__`` names the columns the tracking listener watches.
  An ordinary field edit posts itself, with no service code involved.
* ``services/chatter_log.py`` posts what the listener is blind to -- creates,
  deletions, batches, and the 1:1 satellite tables, which have no thread of
  their own. Those gaps are named in ``api/v1/chatter/README.md``; the tests
  below are what stops them reopening.

Signatures are separate and stay so: a signature re-authenticates its signer,
fixes a content hash, and can go stale when the record beneath it moves.
Flattening one into a message would lose exactly the part that matters.
"""

import uuid
from datetime import UTC, datetime

from .conftest import history, thread


def _create(client, headers, **overrides):
    payload = {"title": "Recorded study", **overrides}
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ── What gets recorded ────────────────────────────────────────────────────────


def test_creating_a_study_is_recorded(client, seeded_config, sr_admin_headers):
    """Chatter's listener reads ``session.dirty``, which a pending insert is not
    in, so a create leaves no trace unless the service says so. "When was this
    made, and by whom" is the first question of any walkthrough."""
    study = _create(client, sr_admin_headers, title="A brand new study")
    text = history(client, sr_admin_headers, study["id"])
    assert "created" in text.lower()
    assert "A brand new study" in text
    # The date is spelled out in the body itself — the message's own
    # timestamp is only ever shown relative ("3 days ago") in the UI, and a
    # printed or exported audit trail would otherwise lose it entirely.
    assert datetime.now(UTC).date().isoformat() in text


def test_the_creation_note_is_attributed(client, seeded_config, sr_admin_headers):
    """To the acting user, not to the system."""
    study = _create(client, sr_admin_headers)
    created = [
        m
        for m in thread(client, sr_admin_headers, study["id"])
        if "created" in (m["body"] or "").lower()
    ]
    assert created, "no creation note"
    assert created[0]["author"] is not None


def test_a_field_change_records_both_sides(client, seeded_config, sr_admin_headers):
    """``title`` is in ``__chatter_track__``, so the listener posts it with no
    service code involved. Both values, because "the title changed" is not
    evidence of anything."""
    study = _create(client, sr_admin_headers, title="Before")
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "After"},
    )
    text = history(client, sr_admin_headers, study["id"])
    assert "Before" in text
    assert "After" in text


def test_a_tracked_change_is_a_tracking_message(
    client, seeded_config, sr_admin_headers
):
    """Not a note a service wrote: the listener's own entry, so it renders as
    "Field: old → new" in the widget exactly as every other module's does."""
    study = _create(client, sr_admin_headers, title="Before")
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "After"},
    )
    tracked = [
        m
        for m in thread(client, sr_admin_headers, study["id"])
        if m["message_type"] == "tracking"
    ]
    assert tracked, "the tracking listener posted nothing"
    fields = {v["field_name"] for m in tracked for v in m["tracking_values"]}
    assert "title" in fields


def test_an_unchanged_field_records_nothing(client, seeded_config, sr_admin_headers):
    """A PATCH that resends the same value must not manufacture history, or the
    thread becomes noise to filter rather than a record to read."""
    study = _create(client, sr_admin_headers, title="Same")
    before = len(thread(client, sr_admin_headers, study["id"]))
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"title": "Same"},
    )
    assert len(thread(client, sr_admin_headers, study["id"])) == before


def test_a_satellite_change_lands_on_the_studys_thread(
    client, seeded_config, sr_admin_headers
):
    """The 1:1 tables spec 9.4 split the study across have no thread of their
    own and no ``__chatter_track__``. Left to the listener their changes would
    simply vanish, so the service posts them to the study -- which is also where
    a reader looks for them."""
    study = _create(client, sr_admin_headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"design": {"sponsor_study_number": "SP-4471"}},
    )
    text = history(client, sr_admin_headers, study["id"])
    assert "Design" in text
    assert "SP-4471" in text


def test_a_transition_records_its_reason(
    client, seeded_config, sr_admin_headers, sale_order_id
):
    """``state`` is tracked, so the move posts itself -- but the listener cannot
    carry *why*, and a transition is one of the places the module still insists
    on a reason."""
    study = _create(client, sr_admin_headers, sale_order_id=sale_order_id)
    moved = client.patch(
        f"/study_radar/studies/{study['id']}/state",
        headers=sr_admin_headers,
        json={"target": "negotiation", "reason": "Client accepted the quotation."},
    )
    assert moved.status_code == 200, moved.text

    text = history(client, sr_admin_headers, study["id"])
    assert "negotiation" in text
    assert "Client accepted the quotation." in text


def test_deleting_a_study_leaves_its_history_behind(
    client, db, seeded_config, sr_admin_headers
):
    """The messages survive the record. Chatter's link is a
    (res_model, res_id) pair with no foreign key, precisely so a cascade
    cannot erase the account of what happened along with the thing it happened
    to.

    Asserted against the table, not the endpoint, because the endpoint cannot
    serve them: chatter.services.require_record re-reads the parent record
    before returning a thread, so a deleted study's history is retained but
    unreachable over HTTP. The old audit endpoints did serve it. Retrieving it
    now means a database query -- which is a real step down for the one case
    the retention exists for, and is written down here rather than glossed.
    """
    from api.v1.chatter.models import Message

    study = _create(client, sr_admin_headers)
    deleted = client.delete(
        f"/study_radar/studies/{study['id']}?reason=Entered in error",
        headers=sr_admin_headers,
    )
    assert deleted.status_code == 204, deleted.text
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
        ).status_code
        == 404
    )

    db.rollback()
    bodies = " ".join(
        m.body or ""
        for m in db.query(Message)
        .filter(
            Message.res_model == "sr_study", Message.res_id == uuid.UUID(study["id"])
        )
        .all()
    )
    assert "deleted" in bodies.lower()
    assert "Entered in error" in bodies


def test_a_deleted_studys_thread_is_not_served(client, seeded_config, sr_admin_headers):
    """Pinning the limitation above so it is a known behaviour rather than a
    surprise: the rows are kept, the endpoint 404s."""
    study = _create(client, sr_admin_headers)
    client.delete(
        f"/study_radar/studies/{study['id']}?reason=Entered in error",
        headers=sr_admin_headers,
    )
    response = client.get(
        f"/chatter/sr_study/{study['id']}/messages", headers=sr_admin_headers
    )
    assert response.status_code == 404, response.text


# ── Reason for change ─────────────────────────────────────────────────────────


def test_editing_a_study_field_needs_no_reason(client, seeded_config, sr_admin_headers):
    """Study operations asked for this prompt to go.

    The GLP flag and the Study Director were regulated, so saving either without
    a justification was a 422. Both are corrected routinely while a study is
    being set up, and a box demanded on every such edit is answered with
    "update" -- worse evidence than no box at all, because it looks like a
    reason.

    The change is still recorded: who, when, before and after.
    """
    study = _create(client, sr_admin_headers)
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"is_glp": True},
    )
    assert response.status_code == 200, response.text
    assert "GLP" in history(client, sr_admin_headers, study["id"])


def test_a_reason_is_still_recorded_when_one_is_offered(
    client, seeded_config, sr_admin_headers
):
    """Offered, not demanded. A caller who takes the trouble to write one means
    it, and dropping it would discard the only thing explaining why."""
    study = _create(client, sr_admin_headers)
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"is_glp": True, "reason": "Sponsor confirmed GLP scope in writing."},
    )
    assert "Sponsor confirmed GLP scope in writing." in history(
        client, sr_admin_headers, study["id"]
    )


def test_a_lifecycle_field_is_not_reachable_through_a_patch(
    client, seeded_config, sr_admin_headers
):
    """The gate is gone from the study's editable fields but not from its
    lifecycle: ``state`` moves through its own endpoint, which collects the
    reason as part of the action rather than as an interruption."""
    study = _create(client, sr_admin_headers)
    response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_admin_headers,
        json={"state": "negotiation"},
    )
    assert response.status_code == 422, response.text
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
        ).json()["state"]
        == "new"
    )


# ── Access ────────────────────────────────────────────────────────────────────


def test_reading_a_studys_history_needs_only_read(
    client, seeded_config, sr_admin_headers, sr_guest_headers
):
    """Chatter inherits the parent record's RBAC through
    ``register_chatter_model(Study, app_name="study_radar")``: whoever can open
    a study can read what happened to it. There is no separate ``export_audit``
    verb any more, because there is no separate log to export."""
    study = _create(client, sr_admin_headers)
    response = client.get(
        f"/chatter/sr_study/{study['id']}/messages", headers=sr_guest_headers
    )
    assert response.status_code == 200, response.text


def test_an_outsider_cannot_read_a_studys_history(
    client, seeded_config, sr_admin_headers, sr_outsider_headers
):
    study = _create(client, sr_admin_headers)
    response = client.get(
        f"/chatter/sr_study/{study['id']}/messages", headers=sr_outsider_headers
    )
    assert response.status_code == 403, response.text


def test_an_unknown_study_has_no_thread(client, seeded_config, sr_admin_headers):
    response = client.get(
        f"/chatter/sr_study/{uuid.uuid4()}/messages", headers=sr_admin_headers
    )
    assert response.status_code == 404, response.text


# ── Electronic signatures ─────────────────────────────────────────────────────


def test_signing_requires_the_correct_password(
    client, seeded_config, sr_admin_identity
):
    """Re-authentication is the point. Holding a session proves someone logged
    in earlier; it does not prove who is at the keyboard now."""
    headers = sr_admin_identity["headers"]
    study = _create(client, headers)

    wrong = client.post(
        f"/study_radar/studies/{study['id']}/signatures",
        headers=headers,
        json={"meaning": "report_approval", "password": "WrongPassword123!"},
    )
    assert wrong.status_code == 401, wrong.text
    assert wrong.json()["code"] == "signature.reauthentication_failed"

    assert (
        client.get(
            f"/study_radar/studies/{study['id']}/signatures", headers=headers
        ).json()
        == []
    )


def test_a_signature_stores_the_attestation_it_was_given_for(
    client, seeded_config, sr_admin_identity
):
    """The record must say what the signer agreed to, not merely that they
    clicked."""
    headers = sr_admin_identity["headers"]
    study = _create(client, headers)
    signed = client.post(
        f"/study_radar/studies/{study['id']}/signatures",
        headers=headers,
        json={
            "meaning": "report_approval",
            "password": sr_admin_identity["creds"]["password"],
        },
    )
    assert signed.status_code == 201, signed.text
    assert "approve this report" in signed.json()["signed_meaning"]
    assert signed.json()["reauth_method"] == "password"


def test_a_signature_notices_when_the_record_beneath_it_changes(
    client, seeded_config, sr_admin_identity
):
    """Not a forgery — the thing that was signed moved. An inspector has to be
    able to see that, so the content hash is checked on every read."""
    headers = sr_admin_identity["headers"]
    study = _create(client, headers)
    client.post(
        f"/study_radar/studies/{study['id']}/signatures",
        headers=headers,
        json={
            "meaning": "report_approval",
            "password": sr_admin_identity["creds"]["password"],
        },
    )
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}/signatures", headers=headers
        ).json()[0]["is_still_valid"]
        is True
    )

    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"is_glp": True, "reason": "Scope changed after approval."},
    )
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}/signatures", headers=headers
        ).json()[0]["is_still_valid"]
        is False
    )


def test_an_unrelated_edit_does_not_invalidate_a_signature(
    client, seeded_config, sr_admin_identity
):
    """A signature must survive someone fixing a typo in the title. Hashing the
    whole row would make every signature fragile enough to be ignored."""
    headers = sr_admin_identity["headers"]
    study = _create(client, headers)
    client.post(
        f"/study_radar/studies/{study['id']}/signatures",
        headers=headers,
        json={
            "meaning": "report_approval",
            "password": sr_admin_identity["creds"]["password"],
        },
    )
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"title": "Typo fixed"},
    )
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}/signatures", headers=headers
        ).json()[0]["is_still_valid"]
        is True
    )


def test_a_signature_also_lands_on_the_study_thread(
    client, seeded_config, sr_admin_identity
):
    """So one history shows signatures in the context of the changes around
    them, rather than as a second system to cross-reference.

    The signature row remains the legal record -- it carries the
    re-authentication and its own hash chain. This is the line telling a reader
    of the history to go and look at it."""
    headers = sr_admin_identity["headers"]
    study = _create(client, headers)
    client.post(
        f"/study_radar/studies/{study['id']}/signatures",
        headers=headers,
        json={
            "meaning": "report_approval",
            "password": sr_admin_identity["creds"]["password"],
        },
    )
    assert "Signed:" in history(client, headers, study["id"])


def test_signing_requires_the_sign_verb(
    client, seeded_config, sr_coordinator_headers, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    response = client.post(
        f"/study_radar/studies/{study['id']}/signatures",
        headers=sr_coordinator_headers,
        json={"meaning": "report_approval", "password": "TestPassword123!"},
    )
    assert response.status_code == 403
