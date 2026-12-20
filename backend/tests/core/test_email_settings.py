"""Notification emails an administrator switches on Settings → Technical →
Email Configuration (core/email_settings.py, company/email_settings.py).

Checks that every sender names its kind (so none slips past the switch), that
a kind switched off is not sent while sign-in emails always are, that a kind
nobody switched follows EMAIL_NOTIFICATIONS_DEFAULT, the page's read and save,
that only an administrator may change it, and the audit trail.
"""

import ast
import uuid
from pathlib import Path

import pytest
from tasks.email import send_email_task

from api.v1.auth.audit import AuthEvent, EventType
from api.v1.company.models import Company, EmailNotificationSetting
from core import email_settings
from core.config import config
from core.email_settings import (
    AUTH,
    SYNAPSE_REMINDERS,
    VETERINARY,
    email_enabled,
)

URL = "/company/email-settings"
APP_DIR = Path(__file__).resolve().parents[2] / "app"

# Files that call `send_email` directly instead of queueing the task, and why
# that is safe: each checks the switch itself, or is an email a user wrote.
DIRECT_SENDERS = {
    "tasks/email.py": "the task: checks email_enabled first",
    "api/v1/synapse/tasks.py": "skips a company whose reminders are off",
    "api/v1/study_radar/services/notifications.py": "records the delivery as off",
    "api/v1/sales/services.py": "a quotation the user composed and sent (COMPOSED)",
    "api/v1/exams/services/notices.py": "report cards with a PDF: checks email_enabled",
    "api/v1/payroll/services/notices.py": "payslips with a PDF: checks email_enabled",
    "api/v1/fees/services/notices.py": "bills, receipts, reminders: checks email_enabled",
    "api/v1/tenants/billing.py": "subscription invoices with a PDF: checks email_enabled",
}


@pytest.fixture(autouse=True)
def no_rows(db):
    """`db` is shared across a worker's tests: a row left behind would switch
    an email off for every later test in the test tenant."""
    db.query(EmailNotificationSetting).delete()
    db.commit()
    yield
    db.rollback()
    db.query(EmailNotificationSetting).delete()
    db.commit()


def _switch(db, company_id, category, enabled):
    db.add(
        EmailNotificationSetting(
            company_id=company_id, category=category, enabled=enabled
        )
    )
    db.commit()


# ── Every sender names its kind ───────────────────────────────────────────────


def _calls(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


def _is_task_delay(call: ast.Call) -> bool:
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr in {"delay", "apply_async"}
        and isinstance(func.value, ast.Name)
        and func.value.id == "send_email_task"
    )


def _is_direct_send(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Name) and call.func.id == "send_email"


def test_every_queued_email_names_its_kind():
    missing = []
    for path in APP_DIR.rglob("*.py"):
        tree = ast.parse(path.read_text(), filename=str(path))
        for call in _calls(tree):
            if _is_task_delay(call) and not any(
                k.arg == "category" for k in call.keywords
            ):
                missing.append(f"{path.relative_to(APP_DIR)}:{call.lineno}")
    assert not missing, (
        "send_email_task.delay(...) without category= — name its kind "
        "(core/email_settings.py) so Settings → Technical → Email "
        f"Configuration can switch it off: {missing}"
    )


def test_only_known_files_call_send_email_directly():
    found = set()
    for path in APP_DIR.rglob("*.py"):
        tree = ast.parse(path.read_text(), filename=str(path))
        if any(_is_direct_send(c) for c in _calls(tree)):
            found.add(str(path.relative_to(APP_DIR)))
    unexpected = found - set(DIRECT_SENDERS)
    assert not unexpected, (
        "These call send_email directly, past the email switches; queue "
        f"send_email_task with a category instead: {sorted(unexpected)}"
    )


def test_every_kind_on_the_page_is_unique_and_described():
    keys = [k.key for k in email_settings.KINDS]
    assert len(keys) == len(set(keys))
    assert not set(keys) & email_settings.ALWAYS_SENT
    assert all(k.area and k.label and k.description for k in email_settings.KINDS)


# ── The switch ────────────────────────────────────────────────────────────────


class TestGate:
    def test_a_kind_switched_off_is_not_sent(
        self, db, seeded_company, mock_send_email_fn
    ):
        _switch(db, seeded_company.id, VETERINARY, False)
        send_email_task.delay(
            "vet@example.com",
            "Case opened",
            "<p>x</p>",
            category=VETERINARY,
            company_id=str(seeded_company.id),
        )
        mock_send_email_fn.assert_not_called()

    def test_a_kind_switched_on_is_sent(self, db, seeded_company, mock_send_email_fn):
        _switch(db, seeded_company.id, VETERINARY, True)
        send_email_task.delay(
            "vet@example.com",
            "Case opened",
            "<p>x</p>",
            category=VETERINARY,
            company_id=str(seeded_company.id),
        )
        mock_send_email_fn.assert_called_once_with(
            "vet@example.com", "Case opened", "<p>x</p>"
        )

    def test_sign_in_emails_always_go(
        self, seeded_company, mock_send_email_fn, monkeypatch
    ):
        monkeypatch.setattr(config, "EMAIL_NOTIFICATIONS_DEFAULT", False)
        send_email_task.delay(
            "a@example.com", "Your code", "<p>1234</p>", category=AUTH
        )
        mock_send_email_fn.assert_called_once()

    def test_a_kind_nobody_switched_follows_the_environment(
        self, db, seeded_company, monkeypatch
    ):
        monkeypatch.setattr(config, "EMAIL_NOTIFICATIONS_DEFAULT", False)
        assert not email_enabled(SYNAPSE_REMINDERS, seeded_company.id, db=db)
        monkeypatch.setattr(config, "EMAIL_NOTIFICATIONS_DEFAULT", True)
        assert email_enabled(SYNAPSE_REMINDERS, seeded_company.id, db=db)

    def test_one_company_switch_never_touches_another(self, db, seeded_company):
        other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        _switch(db, other.id, VETERINARY, False)
        assert email_enabled(VETERINARY, seeded_company.id, db=db)
        assert not email_enabled(VETERINARY, other.id, db=db)


# ── The page ──────────────────────────────────────────────────────────────────


class TestPage:
    def test_lists_every_kind_with_the_default(
        self, client, admin_auth_headers, monkeypatch
    ):
        monkeypatch.setattr(config, "EMAIL_NOTIFICATIONS_DEFAULT", False)
        resp = client.get(URL, headers=admin_auth_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["default_enabled"] is False
        assert [k["key"] for k in body["kinds"]] == [
            k.key for k in email_settings.KINDS
        ]
        assert all(
            k["enabled"] is False and k["customized"] is False for k in body["kinds"]
        )

    def test_switching_a_kind_applies_and_is_audited(
        self, client, db, admin_auth_headers, admin_user, seeded_company, monkeypatch
    ):
        monkeypatch.setattr(config, "EMAIL_NOTIFICATIONS_DEFAULT", True)
        resp = client.patch(
            URL,
            json={"settings": {SYNAPSE_REMINDERS: False}},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        kind = next(k for k in resp.json()["kinds"] if k["key"] == SYNAPSE_REMINDERS)
        assert kind == {**kind, "enabled": False, "customized": True}
        assert resp.json()["updated_by_name"]
        assert not email_enabled(SYNAPSE_REMINDERS, seeded_company.id, db=db)

        event = (
            db.query(AuthEvent)
            .filter(AuthEvent.event_type == EventType.email_settings_changed)
            .order_by(AuthEvent.created_at.desc())
            .first()
        )
        assert event is not None
        assert event.detail["changes"] == [
            {"field": "Synapse — Unread message reminders", "from": "On", "to": "Off"}
        ]

    def test_saving_the_same_value_logs_nothing(
        self, client, db, admin_auth_headers, monkeypatch
    ):
        monkeypatch.setattr(config, "EMAIL_NOTIFICATIONS_DEFAULT", True)
        before = (
            db.query(AuthEvent)
            .filter(AuthEvent.event_type == EventType.email_settings_changed)
            .count()
        )
        client.patch(
            URL, json={"settings": {VETERINARY: False}}, headers=admin_auth_headers
        )
        client.patch(
            URL, json={"settings": {VETERINARY: False}}, headers=admin_auth_headers
        )
        after = (
            db.query(AuthEvent)
            .filter(AuthEvent.event_type == EventType.email_settings_changed)
            .count()
        )
        assert after == before + 1

    def test_an_unknown_kind_is_refused(self, client, admin_auth_headers):
        resp = client.patch(
            URL, json={"settings": {"nope": False}}, headers=admin_auth_headers
        )
        assert resp.status_code == 422
        assert "Unknown email kind 'nope'." in resp.text

    def test_sign_in_emails_cannot_be_switched(self, client, admin_auth_headers):
        resp = client.patch(
            URL, json={"settings": {AUTH: False}}, headers=admin_auth_headers
        )
        assert resp.status_code == 422

    def test_only_an_administrator_may_read_or_change_it(self, client, auth_headers):
        assert client.get(URL, headers=auth_headers).status_code == 403
        resp = client.patch(
            URL, json={"settings": {VETERINARY: False}}, headers=auth_headers
        )
        assert resp.status_code == 403
