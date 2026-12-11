"""Jinja2 environment + render helper for SOP email reminders.

Templates live next to this module (see ../templates/). Loaded once at
import time via FileSystemLoader; rendered on demand.

HTML is auto-escaped, so caller-supplied strings are safe to interpolate.
"""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def render_template(name: str, **context) -> str:
    """Render a template by file name with the given context.

    Args:
        name: Filename (e.g. "sop_reminder_employee.html").
        **context: Variables exposed in the template.

    Returns:
        The rendered HTML string.
    """
    return _env.get_template(name).render(**context)
