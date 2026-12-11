"""Plain HTML-string email templates for Synapse notifications, following
``core/email_templates.py``'s convention (a function per template, returning
an HTML string ready for ``core/mail_engines.py::send_email``)."""

from core.config import config


def synapse_reminder_email(
    sender_name: str,
    conversation_title: str,
    message_preview: str,
    conversation_url: str,
) -> str:
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <h2>New message from {sender_name}</h2>
      <p><strong>{conversation_title}</strong></p>
      <p style="color: #555;">{message_preview}</p>
      <p><a href="{conversation_url}">Open in {config.APP_NAME}</a></p>
    </div>
    """
