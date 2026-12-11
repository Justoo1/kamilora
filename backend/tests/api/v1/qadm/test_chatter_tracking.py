"""QADM records log their important field changes to Chatter, and a user
reference reads as the person's name — not a UUID nobody can interpret."""

from datetime import UTC, datetime

from api.v1.chatter.models import Message, MessageType

from .conftest import auth_only, user_id


def _tracking_values(db, res_model, res_id):
    db.expire_all()
    messages = (
        db.query(Message)
        .filter(
            Message.res_model == res_model,
            Message.res_id == res_id,
            Message.message_type == MessageType.tracking,
        )
        .all()
    )
    return {tv.field_name: tv for m in messages for tv in m.tracking_values}


def _note_bodies(db, res_model, res_id) -> list[str]:
    db.expire_all()
    messages = (
        db.query(Message)
        .filter(
            Message.res_model == res_model,
            Message.res_id == res_id,
            Message.message_type == MessageType.note,
        )
        .all()
    )
    return [m.body for m in messages if m.body]


def test_creating_an_audit_records_the_date(
    client, db, seeded_config, qadm_lead_headers
):
    """The creation note's own timestamp is only ever shown relative ("3 days
    ago") in the UI, and a printed or exported audit trail would otherwise
    lose the creation date entirely — so it is spelled out in the body."""
    headers = auth_only(qadm_lead_headers)
    audit = client.post(
        "/qadm/audits", headers=headers, json={"audit_type": "protocol"}
    ).json()

    bodies = _note_bodies(db, "qadm_audit", audit["id"])
    assert any("created" in b.lower() for b in bodies)
    today = datetime.now(UTC).date()
    assert any(f"{today.month:02d}/{today.day:02d}/{today.year}" in b for b in bodies)


def test_audit_edit_tracks_dates_location_and_lead_auditor_by_name(
    client, db, seeded_config, qadm_lead_headers
):
    headers = auth_only(qadm_lead_headers)
    audit = client.post(
        "/qadm/audits", headers=headers, json={"audit_type": "protocol"}
    ).json()

    resp = client.patch(
        f"/qadm/audits/{audit['id']}",
        headers=headers,
        json={
            "lead_auditor_id": user_id(qadm_lead_headers),
            "scheduled_date": "2026-11-02",
            "file_location": r"O:\Studies\QA\audit.docx",
        },
    )
    assert resp.status_code == 200, resp.text

    values = _tracking_values(db, "qadm_audit", audit["id"])
    # Dates read in the company's date format (default MM/DD/YYYY), the same
    # way every screen shows them (CB-05) — not the raw ISO value.
    assert values["scheduled_date"].new_value == "11/02/2026"
    assert values["file_location"].new_value == r"O:\Studies\QA\audit.docx"
    lead = values["lead_auditor_id"]
    assert lead.field_type == "many2one"
    assert lead.old_value is None
    # The role fixture's user has an email and maybe a profile name — either
    # way it is a human label, never the raw id.
    assert lead.new_value and lead.new_value != user_id(qadm_lead_headers)


def test_deviation_edit_tracks_room_by_name(
    client, db, seeded_company, seeded_config, qadm_admin_headers
):
    from api.v1.facility.models import Floor, Room

    headers = auth_only(qadm_admin_headers)
    company_id = seeded_company.id
    floor = Floor(company_id=company_id, name="QA floor")
    db.add(floor)
    db.flush()
    room = Room(
        company_id=company_id, name="Necropsy Suite", floor_id=floor.id, capacity=4
    )
    db.add(room)
    db.commit()

    created = client.post(
        "/qadm/deviations",
        headers=headers,
        json={"record_type": "deviation", "description": "Door left open."},
    )
    assert created.status_code == 200, created.text
    deviation = created.json()

    resp = client.patch(
        f"/qadm/deviations/{deviation['id']}",
        headers=headers,
        json={"room_id": str(room.id)},
    )
    assert resp.status_code == 200, resp.text

    values = _tracking_values(db, "qadm_deviation", deviation["id"])
    assert values["room_id"].field_label == "Room"
    assert values["room_id"].new_value == "Necropsy Suite"


def test_history_recorded_with_raw_ids_displays_names(
    client, db, seeded_company, seeded_config, qadm_admin_headers
):
    """Entries written before FK values were resolved at capture time hold a
    UUID. The thread endpoint shows the referenced row's name instead, and
    the stored entry itself is left untouched."""
    import uuid

    from api.v1.chatter.models import MessageTrackingValue

    headers = auth_only(qadm_admin_headers)
    format_type = client.post(
        "/qadm/document-format-types",
        headers=headers,
        json={
            "name": f"Toxicokinetics (TK) {uuid.uuid4().hex[:6]}",
            "standard_time_frame_days": 14,
        },
    ).json()
    client.post(
        f"/qadm/document-format-types/{format_type['id']}/tasks",
        headers=headers,
        json={"name": "Compile TK tables"},
    )
    production = client.post(
        "/qadm/document-formats",
        headers=headers,
        json={"format_type_id": format_type["id"]},
    ).json()

    owner_id = user_id(qadm_admin_headers)
    deleted_user_id = str(uuid.uuid4())
    message = Message(
        company_id=seeded_company.id,
        res_model="qadm_report_production",
        res_id=production["id"],
        message_type=MessageType.tracking,
        is_internal=True,
    )
    message.tracking_values = [
        MessageTrackingValue(
            company_id=seeded_company.id,
            field_name="dm_owner_id",
            field_label="DM owner",
            old_value=None,
            new_value=owner_id,
            field_type="UUID",
        ),
        MessageTrackingValue(
            company_id=seeded_company.id,
            field_name="qa_owner_id",
            field_label="QA owner",
            old_value=None,
            new_value=deleted_user_id,
            field_type="UUID",
        ),
    ]
    db.add(message)
    db.commit()

    resp = client.get(
        f"/chatter/qadm_report_production/{production['id']}/messages",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    values = {tv["field_name"]: tv for m in resp.json() for tv in m["tracking_values"]}
    assert values["dm_owner_id"]["new_value"] not in (None, owner_id)
    # A user who no longer exists has no name to show; the id stays visible.
    assert values["qa_owner_id"]["new_value"] == deleted_user_id

    db.expire_all()
    stored = db.query(MessageTrackingValue).filter_by(message_id=message.id).all()
    assert {tv.new_value for tv in stored} == {owner_id, deleted_user_id}
