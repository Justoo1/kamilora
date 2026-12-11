"""Centralized PDF report engine — WeasyPrint + Jinja2.

Public API:
    render_pdf(template_name, context) → bytes
    pdf_response(pdf_bytes, filename, *, inline) → fastapi.Response
    fetch_logo_as_base64(logo_url) → str | None

Jinja2 filters available in every template:
    format_currency(amount, currency, decimals=2)
    format_date(value, fmt)          — fmt uses MM/DD/YYYY/MON tokens (MON = 3-letter month, e.g. SEP);
                                       a timestamp prints its day in company.timezone (else REGION_TIMEZONE)
    abs_decimal(value)               — abs(), coerced to Decimal
"""

from __future__ import annotations

import base64
import logging
import mimetypes
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Response, status
from jinja2 import Environment, FileSystemLoader, pass_context, select_autoescape

from core.config import (  # noqa: F401 — used in logo fetch
    R2_PUBLIC_URL,
    UPLOAD_DIR,
    config,
)
from core.storage import BACKEND_LOCAL, BACKEND_R2, open_stored

_log = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "reports"

_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


# ── Jinja2 filters ────────────────────────────────────────────────────────────


def _filter_format_currency(
    amount: Any,
    currency: str = "USD",
    decimals: int = 2,
) -> str:
    try:
        num = float(amount) if amount is not None else 0.0
    except (TypeError, ValueError):
        num = 0.0
    return f"{currency} {num:,.{decimals}f}"


def _zone(tz_name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or config.REGION_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _filter_format_date(
    value: Any, fmt: str = "MM/DD/YYYY", tz: str | None = None
) -> str:
    """A date, or the calendar day of a timestamp. Timestamps are stored in
    UTC; the day printed is the one in the company's time zone (`tz`, else
    the region's) — CB-05. Without it, something done at 10 pm in Chicago
    printed as the next day (US SOP readings, 2026-10-26)."""
    if value is None:
        return ""
    if isinstance(value, str):
        if not value:
            return ""
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(_zone(tz))
    if not isinstance(value, date):
        return str(value)
    # "MON" is a 3-letter month name (e.g. "SEP"); %b gives title case, so the
    # whole result is upper-cased afterwards — harmless for the numeric tokens.
    has_month_name = "MON" in fmt
    python_fmt = (
        fmt.replace("YYYY", "%Y")
        .replace("MON", "%b")
        .replace("MM", "%m")
        .replace("DD", "%d")
    )
    result = value.strftime(python_fmt)
    return result.upper() if has_month_name else result


def _filter_abs_decimal(value: Any) -> Decimal:
    try:
        return abs(Decimal(str(value))) if value is not None else Decimal("0")
    except Exception:
        return Decimal("0")


_env.filters["format_currency"] = _filter_format_currency


@pass_context
def _template_format_date(ctx, value: Any, fmt: str = "MM/DD/YYYY") -> str:
    """format_date in templates: the time zone comes from the template's
    `company` (a context dict or a Company row), else the region's."""
    company = ctx.get("company")
    tz = (
        company.get("timezone")
        if isinstance(company, dict)
        else getattr(company, "timezone", None)
    )
    return _filter_format_date(value, fmt, tz)


_env.filters["format_date"] = _template_format_date
_env.filters["abs_decimal"] = _filter_abs_decimal


# ── Logo helper ───────────────────────────────────────────────────────────────


def fetch_logo_as_base64(logo_url: str | None) -> str | None:
    """Fetch company logo and return a data-URI for HTML <img src="..."> embedding.

    Supports:
      /uploads/<key>               → local disk read via core.storage
      {R2_PUBLIC_URL}/<key>        → R2 fetch via boto3 (no HTTP round-trip)
      http/https URL               → urllib with 3 s timeout (fallback only)

    Returns None silently on any failure so templates skip the logo gracefully.
    """
    if not logo_url:
        return None

    try:
        data: bytes | None = None

        if logo_url.startswith("/uploads/"):
            key = logo_url.removeprefix("/uploads/")
            fh = open_stored(BACKEND_LOCAL, key)
            data = fh.read()  # type: ignore[union-attr]

        elif R2_PUBLIC_URL and logo_url.startswith(R2_PUBLIC_URL):
            key = logo_url.removeprefix(f"{R2_PUBLIC_URL}/")
            fh = open_stored(BACKEND_R2, key)
            data = fh.read()  # type: ignore[union-attr]

        else:
            import urllib.request

            with urllib.request.urlopen(logo_url, timeout=3) as resp:
                data = resp.read()

        if not data:
            return None

        ext = logo_url.rsplit(".", 1)[-1].lower() if "." in logo_url else "png"
        mime = mimetypes.guess_type(f"x.{ext}")[0] or "image/png"
        b64 = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{b64}"

    except Exception as exc:
        _log.debug("fetch_logo_as_base64 failed for %s: %s", logo_url, exc)
        return None


# ── Core functions ────────────────────────────────────────────────────────────


def render_pdf(template_name: str, context: dict[str, Any]) -> bytes:
    """Render ``template_name`` with ``context`` → PDF bytes via WeasyPrint.

    Call this from async endpoints via ``asyncio.to_thread(render_pdf, ...)``.
    Raises HTTPException(500) on render failure.
    """
    from weasyprint import HTML as WeasyHTML  # local import avoids startup cost

    template = _env.get_template(template_name)
    html_str = template.render(**context)
    try:
        return WeasyHTML(string=html_str, base_url=None).write_pdf()
    except Exception as exc:
        _log.error("WeasyPrint render failed for %s: %s", template_name, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="PDF generation failed",
        ) from exc


def pdf_response(
    pdf_bytes: bytes,
    filename: str,
    *,
    inline: bool = True,
) -> Response:
    """Wrap PDF bytes in a FastAPI Response with correct headers.

    inline=True  → no Content-Disposition (the browser previews application/pdf)
    inline=False → Content-Disposition: attachment; filename=...  (force download)

    Inline responses deliberately name no file. Download managers (Internet
    Download Manager and its browser integration) treat any response carrying
    a filename — or any URL ending in .pdf — as a download, abort the page's
    fetch() and take it over, and the Print button fails with no status. The
    frontend fetches these with a Bearer token and opens the bytes as a blob:
    URL, where the header does nothing anyway. Keep PDF route paths free of a
    .pdf extension for the same reason.
    """
    headers = {"Content-Length": str(len(pdf_bytes))}
    if not inline:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(content=pdf_bytes, media_type="application/pdf", headers=headers)
