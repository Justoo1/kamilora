"""Tests for the send_sop_reminder helper.

Uses the autouse mock_send_email fixture from tests/conftest.py to assert
that the Celery task is queued with the right payload — no real email goes
out.
"""

from unittest.mock import patch

from api.v1.sop_tracker.services.email import send_sop_reminder


def test_send_sop_reminder_queues_email_with_rendered_body():
    """Helper renders the template and queues the Celery task with the right
    recipient + subject + a body containing the interpolated variables."""
    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        send_sop_reminder(
            recipient_email="alice@example.com",
            company_id=None,
            subject="SOP reminder",
            template="sop_reminder_employee.html",
            context={
                "employee_name": "Alice",
                "document_name": "Critical SOP",
                "document_code": "CR:001:01",
                "days_left": 2,
                "reading_url": "https://example.com/r/abc",
            },
        )

        mock_task.delay.assert_called_once()
        call_args = mock_task.delay.call_args
        kwargs = call_args.kwargs

        # Recipient + subject must be passed exactly as given.
        assert (
            kwargs.get("to") == "alice@example.com"
            or call_args.args[0] == "alice@example.com"
        )
        assert kwargs.get("subject") == "SOP reminder" or (
            len(call_args.args) >= 2 and call_args.args[1] == "SOP reminder"
        )

        # The body should be the rendered template, not the raw template name.
        body = (
            kwargs.get("body")
            or kwargs.get("html_body")
            or (call_args.args[2] if len(call_args.args) >= 3 else None)
        )
        assert body is not None and "Alice" in body
        assert "Critical SOP" in body
        assert "CR:001:01" in body
        # Its kind, so Settings → Technical → Email Configuration can stop it.
        assert kwargs.get("category") == "sop_tracker"


def test_send_sop_reminder_escapes_html_in_context():
    """Variables are auto-escaped at render time (already covered by
    email_templates tests). Just confirm the helper passes through the
    escaped body to send_email_task."""
    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        send_sop_reminder(
            recipient_email="x@example.com",
            company_id=None,
            subject="X",
            template="sop_reminder_employee.html",
            context={
                "employee_name": "<script>alert(1)</script>",
                "document_name": "doc",
                "document_code": "code",
                "days_left": 1,
                "reading_url": "https://example.com",
            },
        )

        assert mock_task.delay.called
        call_args = mock_task.delay.call_args
        kwargs = call_args.kwargs
        body = kwargs.get("body") or kwargs.get("html_body") or call_args.args[2]
        assert "<script>" not in body
        assert "&lt;script&gt;" in body
