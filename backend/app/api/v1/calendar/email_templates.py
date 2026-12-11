"""Plain HTML-string email templates for calendar notifications, following
``core/email_templates.py``'s convention (a function per template, returning
an HTML string ready for ``core/mail_engines.py::send_email``)."""

from datetime import datetime

from core.config import config


def _fmt(dt: datetime) -> str:
    return dt.strftime("%A, %B %d, %Y at %I:%M %p %Z")


def calendar_invite_email(
    title: str, start_at: datetime, end_at: datetime, location: str | None
) -> str:
    where = f"<p><strong>Location:</strong> {location}</p>" if location else ""
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <h2>You've been invited: {title}</h2>
      <p><strong>When:</strong> {_fmt(start_at)} – {_fmt(end_at)}</p>
      {where}
      <p>Open the calendar in {config.APP_NAME} to accept or decline this invitation.</p>
    </div>
    """


def calendar_reminder_email(title: str, start_at: datetime, minutes_before: int) -> str:
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <h2>Reminder: {title}</h2>
      <p>Starts at {_fmt(start_at)} ({minutes_before} minute(s) from now).</p>
    </div>
    """


def calendar_cancel_email(title: str, start_at: datetime) -> str:
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <h2>Cancelled: {title}</h2>
      <p>This event, originally scheduled for {_fmt(start_at)}, has been cancelled.</p>
    </div>
    """
