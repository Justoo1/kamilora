import resend

from core.config import config


def send_email(
    to: str,
    subject: str,
    html_body: str,
    attachments: list[dict] | None = None,
) -> None:
    """Send an email via Resend.

    `attachments`, when given, is Resend's own shape: a list of
    ``{"filename": str, "content": list[int]}`` (raw bytes as a list of
    integers — see ``resend.emails._attachment.Attachment``).
    """
    resend.api_key = config.RESEND_API_KEY
    params = {
        "from": config.EMAIL_FROM,
        "to": to,
        "subject": subject,
        "html": html_body,
    }
    if attachments:
        params["attachments"] = attachments
    resend.Emails.send(params)
