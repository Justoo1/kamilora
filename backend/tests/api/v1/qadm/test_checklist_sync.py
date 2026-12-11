"""Open documents follow their format type's checklist (2026-10-19).

Before this, a document's checklist was a copy taken at creation: a task
deactivated or made optional on the format type stayed on — and stayed
required on — every open document, and a task added later never reached them.
"""

from __future__ import annotations

from .conftest import auth_only
from .test_document_format import (
    _create_format_type,
    _create_production,
    _create_task_template,
    _list_tasks,
    _transition,
    _transition_task,
)


def _patch_template(client, headers, template_id, **body):
    response = client.patch(
        f"/qadm/document-format-task-templates/{template_id}",
        headers=auth_only(headers),
        json=body,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _by_name(tasks):
    return {t["name"]: t for t in tasks}


def _setup(client, lead, dm):
    ft = _create_format_type(client, lead, name="ECG")
    done = _create_task_template(
        client, lead, ft["id"], name="Report done", sequence=0, is_required=True
    )
    sent = _create_task_template(
        client, lead, ft["id"], name="Report sent", sequence=1, is_required=True
    )
    production = _create_production(client, dm, ft["id"])
    return ft, done, sent, production


def test_deactivating_a_task_removes_it_from_open_documents_until_started(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    _, _, sent, production = _setup(client, qadm_lead_headers, qadm_report_dm_headers)

    _patch_template(client, qadm_lead_headers, sent["id"], is_active=False)
    names = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))
    assert "Report sent" not in names
    assert "Report done" in names

    # Reactivated → back on the open document, not started.
    _patch_template(client, qadm_lead_headers, sent["id"], is_active=True)
    names = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))
    assert names["Report sent"]["state"] == "pending"


def test_unticking_required_makes_the_task_optional_on_open_documents(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    _, done, sent, production = _setup(
        client, qadm_lead_headers, qadm_report_dm_headers
    )
    _patch_template(client, qadm_lead_headers, sent["id"], is_required=False)

    names = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))
    assert names["Report sent"]["is_required"] is False
    assert names["Report done"]["is_required"] is True

    # The review gate follows: only "Report done" still has to be finished.
    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")
    task_id = names["Report done"]["id"]
    for target in ("in_progress", "completed"):
        r = _transition_task(
            client, qadm_report_dm_headers, production["id"], task_id, target
        )
        assert r.status_code == 200, r.text
    r = _transition(client, qadm_report_dm_headers, production["id"], "qa_action")
    assert r.status_code == 200, r.text


def test_a_completed_task_is_kept_but_no_longer_required_when_deactivated(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    _, done, _, production = _setup(client, qadm_lead_headers, qadm_report_dm_headers)
    _transition(client, qadm_report_dm_headers, production["id"], "dm_action")
    task_id = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))[
        "Report done"
    ]["id"]
    for target in ("in_progress", "completed"):
        _transition_task(
            client, qadm_report_dm_headers, production["id"], task_id, target
        )

    _patch_template(client, qadm_lead_headers, done["id"], is_active=False)

    kept = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))[
        "Report done"
    ]
    assert kept["state"] == "completed"
    assert kept["is_required"] is False
    assert kept["on_format_type"] is False


def test_a_task_added_to_the_format_type_reaches_open_documents(
    client, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    ft, _, _, production = _setup(client, qadm_lead_headers, qadm_report_dm_headers)
    _create_task_template(
        client,
        qadm_lead_headers,
        ft["id"],
        name="Report redo",
        sequence=2,
        is_required=False,
    )
    redo = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))[
        "Report redo"
    ]
    assert redo["state"] == "pending"
    assert redo["is_required"] is False
    assert redo["on_format_type"] is True


def test_a_document_created_before_the_change_corrects_itself_when_opened(
    client, db, seeded_config, qadm_lead_headers, qadm_report_dm_headers
):
    """Documents that went stale before this fix (staging's ECG record) heal
    the next time their checklist is read, with a note in their history."""
    from api.v1.chatter.models import Message
    from api.v1.qadm.models import DocumentFormatTaskTemplate

    _, _, sent, production = _setup(client, qadm_lead_headers, qadm_report_dm_headers)
    # Change the template behind the service's back, as old data looks.
    db.query(DocumentFormatTaskTemplate).filter(
        DocumentFormatTaskTemplate.id == sent["id"]
    ).update({"is_active": False})
    db.commit()

    names = _by_name(_list_tasks(client, qadm_report_dm_headers, production["id"]))
    assert "Report sent" not in names

    notes = (
        db.query(Message)
        .filter(Message.res_id == production["id"])
        .filter(Message.body.like("Checklist updated%"))
        .all()
    )
    assert len(notes) == 1
    assert "removed 'Report sent'" in notes[0].body

    # Reading again changes nothing and logs nothing more.
    _list_tasks(client, qadm_report_dm_headers, production["id"])
    assert (
        db.query(Message)
        .filter(Message.res_id == production["id"])
        .filter(Message.body.like("Checklist updated%"))
        .count()
        == 1
    )
