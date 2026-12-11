"""Deviation Tracker records log their important field changes to Chatter
(Odoo's ``tracking=True`` set), including the responsible-people list, which
lives in child rows and so is logged explicitly."""

from datetime import date, timedelta

from api.v1.chatter.models import Message, MessageType

from .conftest import auth_only, user_id


def _messages(db, res_model, res_id, message_type):
    db.expire_all()
    return (
        db.query(Message)
        .filter(
            Message.res_model == res_model,
            Message.res_id == res_id,
            Message.message_type == message_type,
        )
        .all()
    )


def _tracking_values(db, res_model, res_id):
    return {
        tv.field_name: tv
        for m in _messages(db, res_model, res_id, MessageType.tracking)
        for tv in m.tracking_values
    }


def _create_deviation(client, headers):
    resp = client.post(
        "/deviation_tracker/deviations",
        headers=auth_only(headers),
        json={
            "record_type": "deviation",
            "description": "Cage card missing on rack 3.",
            "date_of_occurrence": "2026-01-01",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_creating_a_deviation_records_the_date(
    client, db, seeded_config, dvt_admin_headers
):
    """The creation note's own timestamp is only ever shown relative ("3 days
    ago") in the UI, and a printed or exported audit trail would otherwise
    lose the creation date entirely — so it is spelled out in the body."""
    deviation_id = _create_deviation(client, dvt_admin_headers)

    bodies = [
        m.body
        for m in _messages(db, "dvt_deviation", deviation_id, MessageType.note)
        if m.body
    ]
    assert any("created" in b.lower() for b in bodies)
    assert any(date.today().isoformat() in b for b in bodies)


def test_deviation_edit_tracks_dates_and_reporter_by_name(
    client, db, seeded_config, dvt_admin_headers
):
    deviation_id = _create_deviation(client, dvt_admin_headers)

    resp = client.patch(
        f"/deviation_tracker/deviations/{deviation_id}",
        headers=auth_only(dvt_admin_headers),
        json={
            "date_of_occurrence": "2026-01-03",
            "study_day": "Day 3",
            "reported_by_id": user_id(dvt_admin_headers),
        },
    )
    assert resp.status_code == 200, resp.text

    values = _tracking_values(db, "dvt_deviation", deviation_id)
    assert values["date_of_occurrence"].old_value == "2026-01-01"
    assert values["date_of_occurrence"].new_value == "2026-01-03"
    assert values["study_day"].new_value == "Day 3"
    reporter = values["reported_by_id"]
    assert reporter.field_type == "many2one"
    assert reporter.new_value and reporter.new_value != user_id(dvt_admin_headers)


def test_responsible_people_change_is_logged(
    client, db, seeded_config, dvt_reporter_headers, dvt_investigator_headers
):
    deviation_id = _create_deviation(client, dvt_reporter_headers)
    url = f"/deviation_tracker/deviations/{deviation_id}/responsible"
    headers = auth_only(dvt_investigator_headers)

    client.put(url, headers=headers, json={"user_ids": [user_id(dvt_reporter_headers)]})
    # Same set again: nothing changed, so nothing new is logged.
    client.put(url, headers=headers, json={"user_ids": [user_id(dvt_reporter_headers)]})
    client.put(url, headers=headers, json={"user_ids": []})

    notes = [
        m
        for m in _messages(db, "dvt_deviation", deviation_id, MessageType.note)
        if m.body.startswith("Individuals responsible")
    ]
    assert len(notes) == 2, [n.body for n in notes]
    assert any("added" in n.body for n in notes)
    assert any("removed" in n.body for n in notes)
    assert all(str(n.author_id) == user_id(dvt_investigator_headers) for n in notes)


def test_capa_edit_tracks_plan_and_target_date(
    client, db, seeded_config, dvt_admin_headers
):
    deviation_id = _create_deviation(client, dvt_admin_headers)
    capa = client.post(
        f"/deviation_tracker/deviations/{deviation_id}/convert-to-capa",
        headers=auth_only(dvt_admin_headers),
    )
    assert capa.status_code == 200, capa.text
    capa_id = capa.json()["id"]
    # A future target: a past one would leave an overdue CAPA in the shared
    # test tenant for the escalation-sweep test to count.
    target = (date.today() + timedelta(days=60)).isoformat()

    resp = client.patch(
        f"/deviation_tracker/capas/{capa_id}",
        headers=auth_only(dvt_admin_headers),
        json={
            "corrective_action": "Reprint and re-hang cage cards.",
            "target_completion_date": target,
        },
    )
    assert resp.status_code == 200, resp.text

    values = _tracking_values(db, "dvt_capa", capa_id)
    assert values["corrective_action"].new_value == "Reprint and re-hang cage cards."
    assert values["target_completion_date"].new_value == target
    # Converting also linked the CAPA back onto the deviation — tracked there.
    assert "capa_id" in _tracking_values(db, "dvt_deviation", deviation_id)
