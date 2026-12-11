"""Row edits and deletions leave a note on the animal's thread.

The users asked for everyone to be able to fix a weight entered wrong. Odoo
allowed it and kept nothing: a corrected weighing was indistinguishable from
one typed right. Every edit and deletion here is written onto the animal's
chatter, old value → new, by whoever did it.
"""

from datetime import date

from .conftest import BASE

TODAY = date.today()
# The company's date format, as the notes write dates (MM/DD/YYYY by default).
SHOWN = TODAY.strftime("%m/%d/%Y")


def _thread(client, headers, test_system_id):
    response = client.get(
        f"/chatter/tms.test_system/{test_system_id}/messages", headers=headers
    )
    assert response.status_code == 200, response.text
    return [m["body"] for m in response.json()]


def _weight(client, headers, test_system_id, **over):
    body = {"weighed_on": TODAY.isoformat(), "value": "469.3", "unit": "grams", **over}
    response = client.post(
        f"{BASE}/test-systems/{test_system_id}/weights", headers=headers, json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_editing_a_weight_writes_old_and_new_to_the_thread(
    client, user_headers, test_system
):
    """A technician, not an admin: the people who weigh are the people who
    correct."""
    weight = _weight(client, user_headers, test_system["id"], comment="BCS3.5")
    before = _thread(client, user_headers, test_system["id"])

    response = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/weights/{weight['id']}",
        headers=user_headers,
        json={"value": "458.3"},
    )
    assert response.status_code == 200, response.text

    new = [
        m for m in _thread(client, user_headers, test_system["id"]) if m not in before
    ]
    assert len(new) == 1, new
    note = new[0]
    assert note.startswith(f"Weight of {SHOWN} edited:")
    assert "Weight (g) 469.3 → 458.3" in note
    # Only what changed. The comment was left alone and is not mentioned.
    assert "BCS3.5" not in note


def test_an_edit_that_changes_nothing_writes_nothing(client, user_headers, test_system):
    weight = _weight(client, user_headers, test_system["id"])
    before = _thread(client, user_headers, test_system["id"])
    client.patch(
        f"{BASE}/test-systems/{test_system['id']}/weights/{weight['id']}",
        headers=user_headers,
        json={"value": "469.3", "unit": "grams"},
    )
    assert _thread(client, user_headers, test_system["id"]) == before


def test_deleting_a_weight_keeps_what_it_said(client, admin_headers, test_system):
    weight = _weight(client, admin_headers, test_system["id"], comment="BCS3.5")
    before = _thread(client, admin_headers, test_system["id"])

    response = client.delete(
        f"{BASE}/test-systems/{test_system['id']}/weights/{weight['id']}",
        headers=admin_headers,
    )
    assert response.status_code == 204, response.text

    new = [
        m for m in _thread(client, admin_headers, test_system["id"]) if m not in before
    ]
    assert len(new) == 1, new
    assert new[0].startswith(f"Weight of {SHOWN} deleted. It said:")
    assert "Weight (g) 469.3" in new[0]
    assert "Comment BCS3.5" in new[0]


def test_the_generic_record_types_are_covered_too(client, admin_headers, test_system):
    """Nine tables share one implementation; the note comes from that one place."""
    created = client.post(
        f"{BASE}/test-systems/{test_system['id']}/wormings",
        headers=admin_headers,
        json={"wormed_on": TODAY.isoformat(), "medication": "Panacur"},
    ).json()
    before = _thread(client, admin_headers, test_system["id"])

    client.patch(
        f"{BASE}/test-systems/{test_system['id']}/wormings/{created['id']}",
        headers=admin_headers,
        json={"medication": "Ivermectin"},
    )
    new = [
        m for m in _thread(client, admin_headers, test_system["id"]) if m not in before
    ]
    assert new == [f"Worming of {SHOWN} edited: Medication Panacur → Ivermectin"]


def test_the_note_names_who_did_it(client, user_headers, test_system):
    weight = _weight(client, user_headers, test_system["id"])
    client.patch(
        f"{BASE}/test-systems/{test_system['id']}/weights/{weight['id']}",
        headers=user_headers,
        json={"comment": "re-weighed"},
    )
    messages = client.get(
        f"/chatter/tms.test_system/{test_system['id']}/messages", headers=user_headers
    ).json()
    note = next(m for m in messages if "edited" in m["body"])
    # The author is the acting user, not blank and not the system.
    assert note["author"] is not None
    assert note["is_internal"] is True


def test_the_note_reads_as_the_screens_do(client, db, admin_headers, test_system):
    """Labels from the forms, people by name, dates in the company's format,
    ticks as Yes or No: never a column name or a database id (how-to dry run,
    2026-10-12)."""
    from api.v1.user_profiles.models import UserProfile

    weight = _weight(client, admin_headers, test_system["id"])
    profile = (
        db.query(UserProfile)
        .filter(UserProfile.user_id == weight["recorded_by"]["id"])
        .one()
    )
    profile.full_name = "Alex Admin"
    db.commit()
    study = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=admin_headers,
        json={"study_number": "MPK-2026-014", "initiated_on": TODAY.isoformat()},
    )
    assert study.status_code == 201, study.text
    before = _thread(client, admin_headers, test_system["id"])

    client.patch(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments/{study.json()['id']}",
        headers=admin_headers,
        json={"is_routine_check": True, "closed_on": TODAY.isoformat()},
    )
    client.delete(
        f"{BASE}/test-systems/{test_system['id']}/weights/{weight['id']}",
        headers=admin_headers,
    )
    new = [
        m for m in _thread(client, admin_headers, test_system["id"]) if m not in before
    ]
    edited = next(m for m in new if "edited" in m)
    assert "Routine Health Check No → Yes" in edited
    assert f"Date of Study Close — → {SHOWN}" in edited
    deleted = next(m for m in new if "deleted" in m)
    assert "Performed By Alex Admin" in deleted
    assert weight["recorded_by"]["id"] not in deleted
    for raw in ("recorded_by_id", "unit_entered", "is_routine_check", "closed_on"):
        assert raw not in edited + deleted
