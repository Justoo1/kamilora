"""Approver notifications for employee document sign-off.

Every employee signature notifies the approvers who can apply the next
signature — an in-app Chatter mention plus an email — and the manual "Notify
approver" button sends the same notice again. Only the employee's direct
manager may approve, and only while they hold the approver role; the notice
goes to them alone, or — when nobody can approve — to the company admins with
the reason and the fix. Runs in a tenant of its own
(`isolated_hr_company`) so the recipient lists are exact: the shared
"Kamilora Test Tenant" accumulates approvers from every other suite.
"""

import re
from unittest.mock import patch

import pytest

from core.config import config

from .test_document_signoff import (
    DOC_TYPES,
    DOC_TYPES_EDITABLE,
    FIXTURE_PIN,
    VALID_SIG,
    _approver_sign,
    _edit,
    _employee_sign,
    _notify_approver,
    _seed,
)
from .test_handson_crud import _register_training_user

_EMAIL_DELAY = "tasks.email.send_email_task.delay"

# (app_name, group) per track for each document's approver duty.
_APPROVER_GROUPS = {
    "hr_training": {
        "perform": "Training Approver - Perform",
        "train": "Training Approver - Train",
    },
    "hr_curriculum": {
        "perform": "Curriculum Approver - Perform",
        "train": "Curriculum Approver - Train",
    },
}


def _approver(client, db, company, doc_type, track="perform", **kw):
    """A user holding only one approver group for `doc_type`'s duty."""
    app_name = "hr_curriculum" if doc_type == "curriculum" else "hr_training"
    group = _APPROVER_GROUPS[app_name][track]
    if app_name == "hr_training":
        return _register_training_user(client, db, company, group, **kw)
    return _register_training_user(
        client, db, company, "Trainee", extra_groups=[(app_name, group)], **kw
    )


def _company_admin(client, db, company):
    _h, user, _e = _register_training_user(client, db, company, "Trainee")
    user.is_admin = True
    db.commit()
    return user


def _emailed(mock_delay):
    """{recipient: html_body} for every queued email."""
    return {c.args[0]: c.args[2] for c in mock_delay.call_args_list}


def _signature_needed(html):
    """The "Signature needed" row's value in an approver email."""
    match = re.search(r"Signature needed</td>\s*<td><strong>([^<]*)</strong>", html)
    assert match, html
    return match.group(1)


def _last_note_recipients(db, employee_id):
    from api.v1.chatter.models import Message, MessageNotification

    msg = (
        db.query(Message)
        .filter(Message.res_model == "employees", Message.res_id == employee_id)
        .order_by(Message.created_at.desc())
        .first()
    )
    assert msg is not None
    return msg, {
        n.user_id
        for n in db.query(MessageNotification).filter(
            MessageNotification.message_id == msg.id
        )
    }


def _manager_approver(client, db, company, doc_type):
    """A user linked to an employee record who holds every approver role
    `doc_type` needs (both tracks on a dual-track document)."""
    app_name = "hr_curriculum" if doc_type == "curriculum" else "hr_training"
    groups = _APPROVER_GROUPS[app_name]
    if doc_type not in ("handson", "curriculum"):
        return _approver(client, db, company, doc_type, link_employee=True)
    if app_name == "hr_training":
        return _register_training_user(
            client,
            db,
            company,
            groups["perform"],
            extra_groups=[(app_name, groups["train"])],
            link_employee=True,
        )
    return _register_training_user(
        client,
        db,
        company,
        "Trainee",
        extra_groups=[(app_name, groups["perform"]), (app_name, groups["train"])],
        link_employee=True,
    )


def _set_manager(db, emp, manager_employee):
    emp.manager_id = manager_employee.id
    db.commit()


def _seed_with_manager(doc_type, client, db, headers, company, **kw):
    """Seed `doc_type` for a new employee whose direct manager can approve it.
    Returns (record, employee, manager_headers, manager_user)."""
    record, emp = _seed(doc_type, client, db, headers, company.id, **kw)
    m_headers, manager, manager_emp = _manager_approver(client, db, company, doc_type)
    _set_manager(db, emp, manager_emp)
    return record, emp, m_headers, manager


def _approve(doc_type, client, headers, employee_id, track="perform"):
    """Approver-sign as `headers` exactly as given (no manager set-up)."""
    body = {
        "document_type": doc_type,
        "source_record_id": str(employee_id),
        "signature": VALID_SIG,
        "pin": FIXTURE_PIN,
    }
    if doc_type in ("handson", "curriculum"):
        body["track"] = track
    return client.post(
        "/hr/signable-documents/approver-sign", json=body, headers=headers
    )


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestDirectManagerIsNotified:
    def test_only_the_direct_manager_is_emailed_and_mentioned(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, manager = _seed_with_manager(
            doc_type, client, db, isolated_hr_admin_headers, company
        )
        _h2, other, _e2 = _approver(client, db, company, doc_type)
        admin = _company_admin(client, db, company)

        with patch(_EMAIL_DELAY) as delay:
            resp = _employee_sign(doc_type, client, emp.id)
        assert resp.status_code == 200, resp.text

        assert set(_emailed(delay)) == {manager.email}
        msg, notified = _last_note_recipients(db, emp.id)
        assert manager.id in notified
        assert other.id not in notified
        assert admin.id not in notified
        assert "Their direct manager, Self Approver" in msg.body
        assert "can't be approved" not in msg.body

    def test_email_links_to_the_document_tab(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _r, emp, _mh, _m = _seed_with_manager(
            doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
        )
        tab = {
            "handson": "training",
            "session": "training",
            "curriculum": "curriculum",
            "cv": "cv",
            "job_description": "job",
            "sop": "sop",
        }[doc_type]

        with patch(_EMAIL_DELAY) as delay:
            _employee_sign(doc_type, client, emp.id)
        (html,) = _emailed(delay).values()
        assert f"/hr/employees/{emp.id}?tab={tab}" in html
        assert "direct manager" in html

    def test_employee_is_not_asked_to_approve_their_own_document(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _h, own_user, _e = _approver(client, db, company, doc_type)
        _r, emp, _mh, manager = _seed_with_manager(
            doc_type,
            client,
            db,
            isolated_hr_admin_headers,
            company,
            employee_user_id=own_user.id,
        )

        with patch(_EMAIL_DELAY) as delay:
            _employee_sign(doc_type, client, emp.id)
        assert set(_emailed(delay)) == {manager.email}
        _msg, notified = _last_note_recipients(db, emp.id)
        assert own_user.id not in notified

    def test_manual_notify_reaches_only_the_direct_manager(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, manager = _seed_with_manager(
            doc_type, client, db, isolated_hr_admin_headers, company
        )
        _approver(client, db, company, doc_type)
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)

        with patch(_EMAIL_DELAY) as delay:
            resp = _notify_approver(doc_type, client, isolated_hr_admin_headers, emp.id)
        assert resp.status_code == 200, resp.text
        assert set(_emailed(delay)) == {manager.email}

    def test_resign_after_edit_notifies_the_manager_again(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        if doc_type == "sop":
            pytest.skip("SOP reading records have no user-editable content")
        record, emp, _mh, manager = _seed_with_manager(
            doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
        )
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)
        _edit(doc_type, client, isolated_hr_admin_headers, record["id"], "v2")

        with patch(_EMAIL_DELAY) as delay:
            resp = _employee_sign(doc_type, client, emp.id)
        assert resp.status_code == 200, resp.text
        assert set(_emailed(delay)) == {manager.email}

    def test_no_manager_tells_the_admins_why(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed(doc_type, client, db, isolated_hr_admin_headers, company.id)
        _h, approver, _e = _approver(client, db, company, doc_type)
        admin = _company_admin(client, db, company)

        with patch(_EMAIL_DELAY) as delay:
            resp = _employee_sign(doc_type, client, emp.id)
        assert resp.status_code == 200, resp.text

        # The approver group can't approve without being the manager, so only
        # the admins hear about it — and why.
        sent = _emailed(delay)
        assert set(sent) == {admin.email}
        html = sent[admin.email]
        assert "company administrator" in html
        assert "has no direct manager set" in html
        assert "Set a direct manager for" in html
        msg, notified = _last_note_recipients(db, emp.id)
        assert admin.id in notified
        assert approver.id not in notified
        assert "can't be approved yet" in msg.body
        assert "has no direct manager set" in msg.body


@pytest.mark.parametrize("doc_type", ["handson", "curriculum"])
class TestDualTrackNotifications:
    def test_manager_is_asked_for_both_tracks(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, manager = _seed_with_manager(
            doc_type, client, db, isolated_hr_admin_headers, company
        )
        _approver(client, db, company, doc_type, "perform")
        _approver(client, db, company, doc_type, "train")

        with patch(_EMAIL_DELAY) as delay:
            _employee_sign(doc_type, client, emp.id)
        sent = _emailed(delay)
        assert set(sent) == {manager.email}
        assert _signature_needed(sent[manager.email]) == "Perform and Train"

    def test_manual_notify_names_only_that_track(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _r, emp, _mh, manager = _seed_with_manager(
            doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
        )
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)

        with patch(_EMAIL_DELAY) as delay:
            _notify_approver(
                doc_type, client, isolated_hr_admin_headers, emp.id, track="train"
            )
        sent = _emailed(delay)
        assert set(sent) == {manager.email}
        assert _signature_needed(sent[manager.email]) == "Train"

    def test_track_the_manager_cannot_sign_goes_to_the_admins(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed(doc_type, client, db, isolated_hr_admin_headers, company.id)
        _h, manager, manager_emp = _approver(
            client, db, company, doc_type, "perform", link_employee=True
        )
        _set_manager(db, emp, manager_emp)
        _h3, train, _e3 = _approver(client, db, company, doc_type, "train")
        admin = _company_admin(client, db, company)

        with patch(_EMAIL_DELAY) as delay:
            _employee_sign(doc_type, client, emp.id)
        sent = _emailed(delay)
        assert set(sent) == {manager.email, admin.email}
        assert _signature_needed(sent[manager.email]) == "Perform"
        admin_html = sent[admin.email]
        assert "Why (Train)" in admin_html
        assert "Train Approver" in admin_html or "Approver - Train" in admin_html
        assert "doesn&#39;t hold" in admin_html
        _msg, notified = _last_note_recipients(db, emp.id)
        assert train.id not in notified


class TestAdminIsToldWhy:
    def _sign_and_capture(self, client, db, headers, company, emp):
        admin = _company_admin(client, db, company)
        with patch(_EMAIL_DELAY) as delay:
            resp = _employee_sign("session", client, emp.id)
        assert resp.status_code == 200, resp.text
        return admin, _emailed(delay)

    def test_manager_without_the_approver_role(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed("session", client, db, isolated_hr_admin_headers, company.id)
        _h, manager, manager_emp = _register_training_user(
            client, db, company, "Trainee", link_employee=True
        )
        _set_manager(db, emp, manager_emp)
        _approver(client, db, company, "session")

        admin, sent = self._sign_and_capture(
            client, db, isolated_hr_admin_headers, company, emp
        )
        assert set(sent) == {admin.email}
        html = sent[admin.email]
        assert "Self Approver" in html
        assert "doesn&#39;t hold" in html
        assert "Training Approver - Perform" in html
        assert "Settings → Users" in html

    def test_inactive_manager(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, manager = _seed_with_manager(
            "session", client, db, isolated_hr_admin_headers, company
        )
        manager.active = False
        db.commit()

        admin, sent = self._sign_and_capture(
            client, db, isolated_hr_admin_headers, company, emp
        )
        assert set(sent) == {admin.email}
        assert f"inactive {config.APP_NAME} user account" in sent[admin.email]

    def test_manager_without_a_user_account(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, _manager = _seed_with_manager(
            "session", client, db, isolated_hr_admin_headers, company
        )
        emp.manager.user_id = None
        db.commit()

        admin, sent = self._sign_and_capture(
            client, db, isolated_hr_admin_headers, company, emp
        )
        assert set(sent) == {admin.email}
        assert f"has no {config.APP_NAME} user account" in sent[admin.email]

    def test_admin_manager_still_needs_the_approver_role(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed("session", client, db, isolated_hr_admin_headers, company.id)
        _h, manager, manager_emp = _register_training_user(
            client, db, company, "Trainee", link_employee=True
        )
        manager.is_admin = True
        db.commit()
        _set_manager(db, emp, manager_emp)

        with patch(_EMAIL_DELAY) as delay:
            _employee_sign("session", client, emp.id)
        # Told as an admin, not asked to approve.
        html = _emailed(delay)[manager.email]
        assert "company administrator" in html
        assert "doesn&#39;t hold" in html

    def test_nobody_to_tell_still_lets_the_employee_sign(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _r, emp = _seed(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        with patch(_EMAIL_DELAY) as delay:
            resp = _employee_sign("session", client, emp.id)
        assert resp.status_code == 200, resp.text
        assert _emailed(delay) == {}


class TestOnlyTheDirectManagerApproves:
    def test_the_direct_manager_can_approve(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _r, emp, m_headers, manager = _seed_with_manager(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company
        )
        with patch(_EMAIL_DELAY):
            _employee_sign("session", client, emp.id)
        resp = _approve("session", client, m_headers, emp.id)
        assert resp.status_code == 200, resp.text
        assert resp.json()["approver"]["id"] == str(manager.id)

    def test_another_approver_is_refused(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, _m = _seed_with_manager(
            "session", client, db, isolated_hr_admin_headers, company
        )
        other_headers, _o, _e = _approver(client, db, company, "session")
        with patch(_EMAIL_DELAY):
            _employee_sign("session", client, emp.id)
        resp = _approve("session", client, other_headers, emp.id)
        assert resp.status_code == 403
        assert "Only Self Approver" in resp.json()["message"]
        assert "direct manager" in resp.json()["message"]

    def test_a_company_admin_who_is_not_the_manager_is_refused(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp, _mh, _m = _seed_with_manager(
            "session", client, db, isolated_hr_admin_headers, company
        )
        admin_headers, admin, _e = _register_training_user(
            client, db, company, "Trainee"
        )
        admin.is_admin = True
        db.commit()
        with patch(_EMAIL_DELAY):
            _employee_sign("session", client, emp.id)
        resp = _approve("session", client, admin_headers, emp.id)
        assert resp.status_code == 403
        assert "Only Self Approver" in resp.json()["message"]

    def test_manager_without_the_approver_role_is_refused(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed("session", client, db, isolated_hr_admin_headers, company.id)
        m_headers, manager, manager_emp = _register_training_user(
            client, db, company, "Trainee", link_employee=True
        )
        manager.is_admin = True  # admin rights don't stand in for the role
        db.commit()
        _set_manager(db, emp, manager_emp)
        with patch(_EMAIL_DELAY):
            _employee_sign("session", client, emp.id)
        resp = _approve("session", client, m_headers, emp.id)
        assert resp.status_code == 403
        assert "doesn't hold" in resp.json()["message"]

    def test_no_manager_means_nobody_can_approve(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed("session", client, db, isolated_hr_admin_headers, company.id)
        approver_headers, _a, _e = _approver(client, db, company, "session")
        with patch(_EMAIL_DELAY):
            _employee_sign("session", client, emp.id)
        resp = _approve("session", client, approver_headers, emp.id)
        assert resp.status_code == 403
        assert "has no direct manager set" in resp.json()["message"]

    @pytest.mark.parametrize("doc_type", ["handson", "curriculum"])
    def test_manager_signs_only_the_track_they_hold(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        _r, emp = _seed(doc_type, client, db, isolated_hr_admin_headers, company.id)
        m_headers, _m, manager_emp = _approver(
            client, db, company, doc_type, "perform", link_employee=True
        )
        _set_manager(db, emp, manager_emp)
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)
        assert (
            _approve(doc_type, client, m_headers, emp.id, "perform").status_code == 200
        )
        assert _approve(doc_type, client, m_headers, emp.id, "train").status_code == 403

    def test_the_document_says_who_approves(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _r, emp, _mh, manager = _seed_with_manager(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company
        )
        with patch(_EMAIL_DELAY):
            resp = _employee_sign("session", client, emp.id)
        route = resp.json()["approval_route"]
        assert route["manager_user_id"] == str(manager.id)
        assert route["manager_name"] == "Self Approver"
        assert route["tracks"] == [
            {
                "track": None,
                "approver_id": str(manager.id),
                "blocker": None,
                "fix": None,
            }
        ]

    def test_the_document_says_why_nobody_can_approve(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _r, emp = _seed(
            "cv", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        with patch(_EMAIL_DELAY):
            resp = _employee_sign("cv", client, emp.id)
        (track,) = resp.json()["approval_route"]["tracks"]
        assert track["approver_id"] is None
        assert "has no direct manager set" in track["blocker"]


class TestNotificationIsBestEffort:
    def test_signature_stands_when_the_notice_fails(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _record, emp = _seed(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        with patch(
            "api.v1.chatter.services.post_message", side_effect=RuntimeError("down")
        ):
            resp = _employee_sign("session", client, emp.id)
        assert resp.status_code == 200, resp.text
        assert resp.json()["employee_signed_date"] is not None

    def test_email_outage_does_not_block_signing(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _record, emp = _seed(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        _approver(client, db, isolated_hr_company, "session")
        with patch(_EMAIL_DELAY, side_effect=ConnectionError("broker down")):
            resp = _employee_sign("session", client, emp.id)
        assert resp.status_code == 200, resp.text

    def test_email_escapes_the_employee_name(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _record, emp = _seed(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        emp.first_name = "<script>alert(1)</script>"
        db.commit()
        _h, _m, manager_emp = _manager_approver(
            client, db, isolated_hr_company, "session"
        )
        _set_manager(db, emp, manager_emp)

        with patch(_EMAIL_DELAY) as delay:
            _employee_sign("session", client, emp.id)
        (html,) = _emailed(delay).values()
        assert "<script>" not in html
        assert "&lt;script&gt;" in html


# ── Voided signatures are logged ─────────────────────────────────────────────


def _void_entries(db, employee_id):
    """The signature-void tracking entries on the employee, oldest first, as
    lists of (label, old, new)."""
    from api.v1.chatter.models import Message, MessageTrackingValue, MessageType

    msgs = (
        db.query(Message)
        .join(MessageTrackingValue, MessageTrackingValue.message_id == Message.id)
        .filter(
            Message.res_model == "employees",
            Message.res_id == employee_id,
            Message.message_type == MessageType.tracking,
            MessageTrackingValue.field_name.like("%\\_signature"),
        )
        .order_by(Message.created_at)
        .distinct()
        .all()
    )
    return [
        (m, [(v.field_label, v.old_value, v.new_value) for v in m.tracking_values])
        for m in msgs
    ]


@pytest.mark.parametrize("doc_type", DOC_TYPES_EDITABLE)
class TestVoidedSignaturesAreLogged:
    def test_edit_logs_each_voided_signature(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        from api.v1.users.models import User

        company = isolated_hr_company
        record, emp = _seed(doc_type, client, db, isolated_hr_admin_headers, company.id)
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)
        assert (
            _approver_sign(
                doc_type, client, isolated_hr_admin_headers, emp.id
            ).status_code
            == 200
        )
        assert _void_entries(db, emp.id) == []

        _edit(doc_type, client, isolated_hr_admin_headers, record["id"], "changed")

        (entry,) = _void_entries(db, emp.id)
        msg, values = entry
        labels = [label.split(" — ", 1)[1] for label, _o, _n in values]
        approver = (
            "Approver signature (Perform)"
            if doc_type in ("handson", "curriculum")
            else "Approver signature"
        )
        assert labels == ["Employee signature", approver]
        for _label, old, new in values:
            assert old.startswith("Signed by ")
            assert new.startswith("Voided (content changed)")
        assert values[0][2].endswith("the employee must sign again")
        # Credited to whoever made the change.
        author = db.query(User).filter(User.id == msg.author_id).one()
        assert author.email.startswith("hr_admin_")

    def test_nothing_logged_when_nothing_was_signed(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        company = isolated_hr_company
        record, emp = _seed(doc_type, client, db, isolated_hr_admin_headers, company.id)
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)
        _edit(doc_type, client, isolated_hr_admin_headers, record["id"], "first")
        # The second edit finds the signatures already voided — no new entry.
        _edit(doc_type, client, isolated_hr_admin_headers, record["id"], "second")
        assert len(_void_entries(db, emp.id)) == 1


class TestVoidLogDetails:
    def test_the_entry_cannot_be_deleted(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        record, emp = _seed(
            "session", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        with patch(_EMAIL_DELAY):
            _employee_sign("session", client, emp.id)
        _edit("session", client, isolated_hr_admin_headers, record["id"], "x")
        ((msg, _values),) = _void_entries(db, emp.id)

        # Not even by the user it is credited to.
        resp = client.delete(
            f"/chatter/messages/{msg.id}", headers=isolated_hr_admin_headers
        )
        assert resp.status_code == 422

    def test_signed_date_uses_the_company_date_format(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        isolated_hr_company.date_format = "YYYY-MM-DD"
        db.commit()
        record, emp = _seed(
            "cv", client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        with patch(_EMAIL_DELAY):
            _employee_sign("cv", client, emp.id)
        _edit("cv", client, isolated_hr_admin_headers, record["id"], "x")
        ((_msg, values),) = _void_entries(db, emp.id)
        assert re.search(r" on \d{4}-\d{2}-\d{2}$", values[0][1]), values[0][1]

    @pytest.mark.parametrize("doc_type", ["handson", "curriculum"])
    def test_employee_resign_logs_both_voided_approver_tracks(
        self, doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        _record, emp = _seed(
            doc_type, client, db, isolated_hr_admin_headers, isolated_hr_company.id
        )
        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)
        for track in ("perform", "train"):
            resp = _approver_sign(
                doc_type, client, isolated_hr_admin_headers, emp.id, track=track
            )
            assert resp.status_code == 200, resp.text

        with patch(_EMAIL_DELAY):
            _employee_sign(doc_type, client, emp.id)

        ((_msg, values),) = _void_entries(db, emp.id)
        assert [(label.split(" — ", 1)[1], new) for label, _o, new in values] == [
            ("Approver signature (Perform)", "Voided (the employee signed again)"),
            ("Approver signature (Train)", "Voided (the employee signed again)"),
        ]
