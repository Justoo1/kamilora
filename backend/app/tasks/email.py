import logging

from app.celery_app import celery
from core.email_settings import email_enabled
from core.mail_engines import send_email

_log = logging.getLogger(__name__)


@celery.task(name="app.tasks.email.send_email_task")
def send_email_task(
    to: str,
    subject: str,
    html_body: str,
    category: str | None = None,
    company_id: str | None = None,
):
    """Send one email, unless its kind (core/email_settings.py) is switched off
    for the company on Settings → Technical → Email Configuration. Callers pass
    ``category`` (and ``company_id`` for a notification) as keywords."""
    if not email_enabled(category, company_id):
        _log.info("email: %s turned off for company %s, not sent", category, company_id)
        return
    send_email(to, subject, html_body)
