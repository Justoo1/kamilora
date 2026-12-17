"""The keystone test: an automatic field-tracking entry is posted, authored by the
acting user, when a tracked field on a Chatter-enabled record changes.

This exercises the whole tricky path end-to-end over HTTP: ``ActorContextMiddleware``
decodes the bearer token into ``current_actor_id`` (in async middleware, so it survives
the threadpool dispatch into the sync endpoint), the ``before_flush`` listener captures
the change, and the ``after_flush`` listener writes the ``tracking`` message + value
rows authored by that user.
"""


def _tracking_messages(client, headers, emp_id):
    resp = client.get(f"/chatter/employees/{emp_id}/messages", headers=headers)
    assert resp.status_code == 200, resp.text
    return [m for m in resp.json() if m["message_type"] == "tracking"]


def test_updating_tracked_field_posts_tracking_message_authored_by_actor(
    client, hr_admin, seeded_employee
):
    emp_id = seeded_employee["id"]

    # Sanity: a freshly created employee has no tracking messages (create != update).
    assert _tracking_messages(client, hr_admin["headers"], emp_id) == []

    # Change a tracked field via the HR update endpoint.
    resp = client.put(
        f"/hr/employees/{emp_id}",
        json={"job_title": "Senior Engineer"},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 200, resp.text

    tracking = _tracking_messages(client, hr_admin["headers"], emp_id)
    assert len(tracking) == 1, f"expected exactly one tracking message, got {tracking}"
    message = tracking[0]

    # Authored by the acting user — the contextvar-propagation assertion.
    assert message["author"] is not None
    assert message["author"]["id"] == str(hr_admin["id"])

    # Carries the correct old → new value for the changed field.
    values = {tv["field_name"]: tv for tv in message["tracking_values"]}
    assert "job_title" in values
    assert values["job_title"]["field_label"] == "Job Title"
    assert values["job_title"]["old_value"] == "Engineer"
    assert values["job_title"]["new_value"] == "Senior Engineer"


def test_enum_field_change_is_tracked_with_readable_values(
    client, hr_admin, seeded_employee
):
    emp_id = seeded_employee["id"]
    resp = client.put(
        f"/hr/employees/{emp_id}",
        json={"status": "on_leave"},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 200, resp.text

    tracking = _tracking_messages(client, hr_admin["headers"], emp_id)
    status_values = [
        tv
        for m in tracking
        for tv in m["tracking_values"]
        if tv["field_name"] == "status"
    ]
    assert status_values, "expected a status tracking value"
    sv = status_values[0]
    # Enum values are shown in the words the screens use (CB-17), never the code.
    assert sv["old_value"] == "Active"
    assert sv["new_value"] == "On Leave"


def test_an_older_entry_stored_as_a_code_is_shown_by_label(
    client, db, hr_admin, seeded_employee
):
    from api.v1.chatter.models import Message, MessageTrackingValue, MessageType
    from api.v1.hr.models import Employee

    emp = db.get(Employee, seeded_employee["id"])
    message = Message(
        res_model="employees",
        res_id=emp.id,
        message_type=MessageType.tracking,
        is_internal=True,
        company_id=emp.company_id,
    )
    message.tracking_values.append(
        MessageTrackingValue(
            field_name="employment_type",
            field_label="Employment Type",
            old_value="full_time",
            new_value="contractor",
            company_id=emp.company_id,
        )
    )
    db.add(message)
    db.commit()

    tracking = _tracking_messages(client, hr_admin["headers"], seeded_employee["id"])
    shown = [
        (tv["old_value"], tv["new_value"])
        for m in tracking
        for tv in m["tracking_values"]
        if tv["field_name"] == "employment_type"
    ]
    # Its own label where the model names one, the code in words otherwise.
    assert ("Full Time", "Contractor") in shown
    db.refresh(message)
    assert message.tracking_values[0].old_value == "full_time", "stored row untouched"


def test_every_tracked_code_column_reads_as_words():
    """No tracked enum column can show a bare code in the history."""
    from sqlalchemy import Enum as SAEnum

    from api.v1.chatter.tracking import value_labels
    from core.model import Base

    for mapper in Base.registry.mappers:
        model = mapper.class_
        for field in getattr(model, "__chatter_track__", None) or {}:
            column = mapper.columns.get(field)
            if column is None or not isinstance(column.type, SAEnum):
                continue
            labels = value_labels(model, field)
            enum_class = column.type.enum_class
            codes = [m.value for m in enum_class] if enum_class else column.type.enums
            for code in codes:
                label = labels[str(code)]
                assert "_" not in label and label[:1].isupper(), (
                    model.__tablename__,
                    field,
                    code,
                    label,
                )
        for field in getattr(model, "__chatter_labels__", None) or {}:
            assert field in model.__chatter_track__, (model.__tablename__, field)


def test_untracked_field_change_posts_no_tracking_message(
    client, hr_admin, seeded_employee
):
    emp_id = seeded_employee["id"]
    # work_phone is NOT in Employee.__chatter_track__.
    resp = client.put(
        f"/hr/employees/{emp_id}",
        json={"work_phone": "+1-555-0000"},
        headers=hr_admin["headers"],
    )
    assert resp.status_code == 200, resp.text
    assert _tracking_messages(client, hr_admin["headers"], emp_id) == []
