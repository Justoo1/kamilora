"""The morning digest email — an HTML string for ``send_email_task``,
following ``facility/email_templates.py``'s convention."""

from datetime import date
from html import escape

from core.config import config

from .digest import DigestItem


def daily_digest_email(
    *, user_name: str, today: date, items: list[DigestItem], base_url: str
) -> str:
    rows = "".join(
        f"""
        <tr>
          <td style="padding:6px 12px 6px 0;font-weight:600;text-align:right;">{item.count}</td>
          <td style="padding:6px 0;">{_linked(item, base_url)}</td>
        </tr>"""
        for item in items
    )
    return f"""
    <div style="font-family: sans-serif; max-width: 560px;">
      <h2>Good morning, {escape(user_name)}</h2>
      <p>Here is what needs your attention in {config.APP_NAME} on {today.strftime("%A, %B %d, %Y")}.</p>
      <table style="border-collapse:collapse;font-size:14px;">{rows}</table>
      <p style="margin-top:16px;">Open the AI Assistant in {config.APP_NAME} to ask about any of these.</p>
      <p style="color:#6b7280;font-size:12px;">These counts come straight from
      the registers you can open; nothing here was written by AI. You get this
      email because you switched on the morning digest in the AI Assistant —
      switch it off there.</p>
    </div>
    """


def _linked(item: DigestItem, base_url: str) -> str:
    label = escape(item.label)
    if not item.link:
        return label
    href = escape(base_url.rstrip("/") + item.link, quote=True)
    return f'<a href="{href}">{label}</a>'
