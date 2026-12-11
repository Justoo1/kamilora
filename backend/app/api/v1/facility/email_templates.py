"""Plain HTML-string email templates for facility notifications, following
``calendar/email_templates.py``'s convention (a function per template,
returning an HTML string ready for ``core/mail_engines.py::send_email``)."""

from datetime import date
from decimal import Decimal

from core.config import config


def _fmt_date(d: date) -> str:
    return d.strftime("%A, %B %d, %Y")


def _fmt_hours(hours: Decimal | float) -> str:
    """Decimal hours as people read them: 11.03 -> "11 h 2 min", 8 -> "8 h".
    Same rule as the frontend's formatHours (lib/facility.ts)."""
    total_minutes = round(float(hours) * 60)
    h, m = divmod(abs(total_minutes), 60)
    sign = "-" if total_minutes < 0 else ""
    if h == 0:
        return f"{sign}{m} min"
    return f"{sign}{h} h" if m == 0 else f"{sign}{h} h {m} min"


def schedule_alert_email(
    *,
    employee_name: str,
    alert_type: str,
    scheduled_hours: Decimal,
    max_hours: Decimal,
) -> str:
    cap = "daily" if alert_type == "daily_exceeded" else "weekly"
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <h2>Over-scheduling alert: {employee_name}</h2>
      <p>{employee_name} is scheduled for {_fmt_hours(scheduled_hours)}, exceeding
      the {cap} cap of {_fmt_hours(max_hours)}.</p>
      <p>Review their facility task assignments in {config.APP_NAME}.</p>
    </div>
    """


def reservation_reminder_email(
    *, reservation_no: str, partner_name: str, checkin_date: date
) -> str:
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <h2>Upcoming reservation: {reservation_no}</h2>
      <p>Your reservation for {partner_name} checks in on
      {_fmt_date(checkin_date)} — less than 24 hours from now.</p>
    </div>
    """
